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

/// Shared REST client connecting Android/iOS Flutter app to SpendGuard AI FastAPI backend.
class ApiClient {
  final OfflineStore store;
  ApiClient({required this.store});

  Future<Map<String, String>> _headers({bool jsonBody = true}) async {
    final token = await store.getAccessToken();
    return {
      if (jsonBody) 'Content-Type': 'application/json',
      if (token != null && token.isNotEmpty) 'Authorization': 'Bearer $token',
    };
  }

  Future<bool> _tryRefresh() async {
    final rt = await store.getRefreshToken();
    if (rt == null || rt.isEmpty) return false;
    final base = await store.getApiBase();
    try {
      final resp = await http
          .post(
            Uri.parse('$base/auth/refresh'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'refresh_token': rt, 'device_name': 'mobile'}),
          )
          .timeout(const Duration(seconds: 12));
      if (resp.statusCode != 200) return false;
      final data = jsonDecode(resp.body) as Map<String, dynamic>;
      await store.saveTokens(
        data['access_token'] as String,
        data['refresh_token'] as String,
      );
      return true;
    } catch (_) {
      return false;
    }
  }

  Future<UserProfile> login(String email, String password) async {
    final base = await store.getApiBase();
    final resp = await http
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
    final resp = await http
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

  Future<List<ReceiptRecord>> fetchReceipts({bool retry = true}) async {
    final base = await store.getApiBase();
    final resp = await http
        .get(Uri.parse('$base/receipts?page_size=100'), headers: await _headers())
        .timeout(const Duration(seconds: 15));
    if (resp.statusCode == 401 && retry && await _tryRefresh()) {
      return fetchReceipts(retry: false);
    }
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

  Future<List<ProductRecord>> fetchProducts({bool retry = true}) async {
    final base = await store.getApiBase();
    final resp = await http
        .get(Uri.parse('$base/products'), headers: await _headers())
        .timeout(const Duration(seconds: 15));
    if (resp.statusCode == 401 && retry && await _tryRefresh()) {
      return fetchProducts(retry: false);
    }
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
  }) async {
    final base = await store.getApiBase();
    final req = http.MultipartRequest('POST', Uri.parse('$base/receipts'));
    final hdrs = await _headers(jsonBody: false);
    req.headers.addAll(hdrs);
    req.fields['doc_type'] = docType;
    if (idempotencyKey != null) req.fields['idempotency_key'] = idempotencyKey;
    req.files.add(await http.MultipartFile.fromPath('file', filePath, filename: filename));
    final streamed = await req.send().timeout(const Duration(seconds: 60));
    final body = await streamed.stream.bytesToString();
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
        // Leave in queue for retry when connectivity recovers
      }
    }
    return synced;
  }

  Future<IntelligenceAnswer> askQuestion(String question) async {
    final base = await store.getApiBase();
    final resp = await http
        .post(
          Uri.parse('$base/intelligence/ask'),
          headers: await _headers(),
          body: jsonEncode({'question': question}),
        )
        .timeout(const Duration(seconds: 15));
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
