import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import '../models/models.dart';
import 'offline_store.dart';

class ApiException implements Exception {
  final int statusCode;
  final String message;
  ApiException(this.statusCode, this.message);
  @override
  String toString() => message;
}

/// Shared REST client with single-flight refresh rotation, 401 retry across all endpoints,
/// server logout revocation, offline queue replay, and sync conflict resolution.
class ApiClient {
  final OfflineStore store;
  final http.Client _http;
  Future<bool>? _refreshInFlight;

  ApiClient({required this.store, http.Client? client}) : _http = client ?? http.Client();

  Future<Map<String, String>> _headers({bool jsonBody = true}) async {
    final token = await store.getAccessToken();
    return {
      if (jsonBody) 'Content-Type': 'application/json',
      if (token != null && token.isNotEmpty) 'Authorization': 'Bearer $token',
    };
  }

  /// Coalesces parallel 401 refresh calls so only ONE token rotation hits the server.
  Future<bool> _tryRefresh() async {
    if (_refreshInFlight != null) return _refreshInFlight!;
    final completer = Completer<bool>();
    _refreshInFlight = completer.future;
    try {
      final rt = await store.getRefreshToken();
      if (rt == null || rt.isEmpty) {
        completer.complete(false);
        return false;
      }
      final base = await store.getApiBase();
      final resp = await _http
          .post(
            Uri.parse('$base/auth/refresh'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'refresh_token': rt, 'device_name': 'mobile'}),
          )
          .timeout(const Duration(seconds: 12));
      if (resp.statusCode != 200) {
        await store.tokenStorage.clearTokens();
        completer.complete(false);
        return false;
      }
      final data = jsonDecode(resp.body) as Map<String, dynamic>;
      await store.saveTokens(
        data['access_token'] as String,
        data['refresh_token'] as String,
      );
      completer.complete(true);
      return true;
    } catch (_) {
      completer.complete(false);
      return false;
    } finally {
      _refreshInFlight = null;
    }
  }

  Future<http.Response> _authedRequest(
    Future<http.Response> Function(String base, Map<String, String> headers) send, {
    bool jsonBody = true,
  }) async {
    final base = await store.getApiBase();
    var resp = await send(base, await _headers(jsonBody: jsonBody));
    if (resp.statusCode == 401 && await _tryRefresh()) {
      resp = await send(base, await _headers(jsonBody: jsonBody));
    }
    return resp;
  }

  Future<UserProfile> login(String email, String password) async {
    final base = await store.getApiBase();
    final resp = await _http
        .post(
          Uri.parse('$base/auth/login'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({
            'email': email,
            'password': password,
            'device_name': Platform.operatingSystem,
          }),
        )
        .timeout(const Duration(seconds: 15));
    if (resp.statusCode != 200) {
      throw ApiException(resp.statusCode, _extractDetail(resp.body));
    }
    final data = jsonDecode(resp.body) as Map<String, dynamic>;
    await store.saveTokens(
      data['access_token'] as String,
      data['refresh_token'] as String,
    );
    return UserProfile.fromJson(data['user'] as Map<String, dynamic>);
  }

  Future<UserProfile> register(
    String fullName,
    String email,
    String password,
  ) async {
    final base = await store.getApiBase();
    final resp = await _http
        .post(
          Uri.parse('$base/auth/register'),
          headers: {'Content-Type': 'application/json'},
          body: jsonEncode({
            'full_name': fullName,
            'email': email,
            'password': password,
            'default_currency': 'INR',
          }),
        )
        .timeout(const Duration(seconds: 15));
    if (resp.statusCode != 201) {
      throw ApiException(resp.statusCode, _extractDetail(resp.body));
    }
    final data = jsonDecode(resp.body) as Map<String, dynamic>;
    await store.saveTokens(
      data['access_token'] as String,
      data['refresh_token'] as String,
    );
    return UserProfile.fromJson(data['user'] as Map<String, dynamic>);
  }

  /// Revoke server refresh token first, then wipe encrypted local tokens and SQLite data.
  Future<void> logout() async {
    try {
      final rt = await store.getRefreshToken();
      final base = await store.getApiBase();
      final hdrs = await _headers();
      await _http
          .post(
            Uri.parse('$base/auth/logout'),
            headers: hdrs,
            body: jsonEncode({if (rt != null) 'refresh_token': rt}),
          )
          .timeout(const Duration(seconds: 8));
    } catch (_) {
      // Always wipe local state even when offline
    } finally {
      await store.clearSession();
    }
  }

  Future<List<ReceiptRecord>> fetchReceipts() async {
    final resp = await _authedRequest(
      (base, headers) => _http
          .get(Uri.parse('$base/receipts?page_size=100'), headers: headers)
          .timeout(const Duration(seconds: 15)),
    );
    if (resp.statusCode != 200) {
      throw ApiException(resp.statusCode, _extractDetail(resp.body));
    }
    final data = jsonDecode(resp.body) as Map<String, dynamic>;
    final list = (data['items'] as List<dynamic>)
        .map((e) => ReceiptRecord.fromJson(e as Map<String, dynamic>))
        .toList();
    await store.cacheReceipts(list);
    await store.setLastSync(DateTime.now().toUtc().toIso8601String());
    return list;
  }

  Future<List<ProductRecord>> fetchProducts() async {
    final resp = await _authedRequest(
      (base, headers) => _http
          .get(Uri.parse('$base/products'), headers: headers)
          .timeout(const Duration(seconds: 15)),
    );
    if (resp.statusCode != 200) {
      throw ApiException(resp.statusCode, _extractDetail(resp.body));
    }
    final list = (jsonDecode(resp.body) as List<dynamic>)
        .map((e) => ProductRecord.fromJson(e as Map<String, dynamic>))
        .toList();
    await store.cacheProducts(list);
    return list;
  }

  Future<ReceiptRecord> uploadReceiptFile({
    required String filePath,
    required String filename,
    String docType = 'purchase',
    String? idempotencyKey,
    bool retry = true,
  }) async {
    final base = await store.getApiBase();
    final req = http.MultipartRequest('POST', Uri.parse('$base/receipts'));
    req.headers.addAll(await _headers(jsonBody: false));
    req.fields['doc_type'] = docType;
    if (idempotencyKey != null) req.fields['idempotency_key'] = idempotencyKey;
    req.files.add(await http.MultipartFile.fromPath('file', filePath, filename: filename));
    final streamed = await _http.send(req).timeout(const Duration(seconds: 60));
    final body = await streamed.stream.bytesToString();
    if (streamed.statusCode == 401 && retry && await _tryRefresh()) {
      return uploadReceiptFile(
        filePath: filePath,
        filename: filename,
        docType: docType,
        idempotencyKey: idempotencyKey,
        retry: false,
      );
    }
    if (streamed.statusCode != 201) {
      throw ApiException(streamed.statusCode, _extractDetail(body));
    }
    return ReceiptRecord.fromJson(jsonDecode(body) as Map<String, dynamic>);
  }

  Future<int> flushUploadQueue() async {
    final queue = await store.getUploadQueue();
    var synced = 0;
    for (final item in queue) {
      try {
        await uploadReceiptFile(
          filePath: item.filePath,
          filename: item.filename,
          docType: item.docType,
          idempotencyKey: 'mobile-${item.id}',
        );
        await store.removeQueuedUpload(item.id);
        synced++;
      } catch (_) {
        // Keep queued for next network recovery
      }
    }
    return synced;
  }

  Future<Map<String, dynamic>> pushMutations() async {
    final muts = await store.getMutationQueue();
    if (muts.isEmpty) {
      return {'applied': <dynamic>[], 'conflicts': <dynamic>[], 'rejected': <dynamic>[]};
    }
    final resp = await _authedRequest(
      (base, headers) => _http
          .post(
            Uri.parse('$base/sync/push'),
            headers: headers,
            body: jsonEncode({'mutations': muts}),
          )
          .timeout(const Duration(seconds: 20)),
    );
    if (resp.statusCode != 200) {
      throw ApiException(resp.statusCode, _extractDetail(resp.body));
    }
    final data = jsonDecode(resp.body) as Map<String, dynamic>;
    for (final id in (data['applied'] as List<dynamic>? ?? [])) {
      await store.removeQueuedMutation(id.toString());
    }
    for (final rej in (data['rejected'] as List<dynamic>? ?? [])) {
      if (rej is Map && rej['client_mutation_id'] != null) {
        await store.removeQueuedMutation(rej['client_mutation_id'].toString());
      }
    }
    return data;
  }

  Future<List<Map<String, dynamic>>> fetchConflicts() async {
    final resp = await _authedRequest(
      (base, headers) => _http
          .get(Uri.parse('$base/sync/conflicts'), headers: headers)
          .timeout(const Duration(seconds: 15)),
    );
    if (resp.statusCode != 200) return [];
    return (jsonDecode(resp.body) as List<dynamic>)
        .map((e) => e as Map<String, dynamic>)
        .toList();
  }

  Future<void> resolveConflict(String id, String resolution) async {
    final resp = await _authedRequest(
      (base, headers) => _http
          .post(
            Uri.parse('$base/sync/conflicts/$id/resolve'),
            headers: headers,
            body: jsonEncode({'resolution': resolution}),
          )
          .timeout(const Duration(seconds: 15)),
    );
    if (resp.statusCode != 200) {
      throw ApiException(resp.statusCode, _extractDetail(resp.body));
    }
  }

  Future<IntelligenceAnswer> askQuestion(String question) async {
    final resp = await _authedRequest(
      (base, headers) => _http
          .post(
            Uri.parse('$base/intelligence/ask'),
            headers: headers,
            body: jsonEncode({'question': question}),
          )
          .timeout(const Duration(seconds: 15)),
    );
    if (resp.statusCode != 200) {
      throw ApiException(resp.statusCode, _extractDetail(resp.body));
    }
    return IntelligenceAnswer.fromJson(
      jsonDecode(resp.body) as Map<String, dynamic>,
    );
  }

  String _extractDetail(String body) {
    try {
      final parsed = jsonDecode(body);
      if (parsed is Map && parsed['detail'] is String) {
        return parsed['detail'] as String;
      }
    } catch (_) {}
    return 'Request failed';
  }
}
