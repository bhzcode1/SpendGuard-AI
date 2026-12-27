import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

import '../models/models.dart';

/// Offline-first local vault & upload queue persisted on-device.
/// Enables full receipt browsing, search, and queued uploads without connectivity.
class OfflineStore {
  static const _kAccess = 'sg_access_token';
  static const _kRefresh = 'sg_refresh_token';
  static const _kApiBase = 'sg_api_base';
  static const _kReceipts = 'sg_cached_receipts';
  static const _kProducts = 'sg_cached_products';
  static const _kUploadQueue = 'sg_upload_queue';
  static const _kLastSync = 'sg_last_sync';

  Future<SharedPreferences> get _prefs => SharedPreferences.getInstance();

  Future<void> saveTokens(String access, String refresh) async {
    final p = await _prefs;
    await p.setString(_kAccess, access);
    await p.setString(_kRefresh, refresh);
  }

  Future<String?> getAccessToken() async => (await _prefs).getString(_kAccess);
  Future<String?> getRefreshToken() async => (await _prefs).getString(_kRefresh);

  Future<void> clearSession() async {
    final p = await _prefs;
    await p.remove(_kAccess);
    await p.remove(_kRefresh);
    await p.remove(_kReceipts);
    await p.remove(_kProducts);
    await p.remove(_kUploadQueue);
    await p.remove(_kLastSync);
  }

  Future<String> getApiBase() async {
    final saved = (await _prefs).getString(_kApiBase);
    // Default Android emulator localhost alias; configurable in Settings
    return saved?.isNotEmpty == true ? saved! : 'http://10.0.2.2:8000/api/v1';
  }

  Future<void> setApiBase(String url) async =>
      (await _prefs).setString(_kApiBase, url.trim());

  Future<void> cacheReceipts(List<ReceiptRecord> items) async {
    final p = await _prefs;
    await p.setString(
      _kReceipts,
      jsonEncode(items.map((e) => e.toJson()).toList()),
    );
  }

  Future<List<ReceiptRecord>> getCachedReceipts() async {
    final raw = (await _prefs).getString(_kReceipts);
    if (raw == null || raw.isEmpty) return [];
    final list = jsonDecode(raw) as List<dynamic>;
    return list
        .map((e) => ReceiptRecord.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> cacheProducts(List<ProductRecord> items) async {
    final p = await _prefs;
    await p.setString(
      _kProducts,
      jsonEncode(items.map((e) => e.toJson()).toList()),
    );
  }

  Future<List<ProductRecord>> getCachedProducts() async {
    final raw = (await _prefs).getString(_kProducts);
    if (raw == null || raw.isEmpty) return [];
    final list = jsonDecode(raw) as List<dynamic>;
    return list
        .map((e) => ProductRecord.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> enqueueUpload(QueuedUpload item) async {
    final cur = await getUploadQueue();
    cur.add(item);
    await (await _prefs).setString(
      _kUploadQueue,
      jsonEncode(cur.map((e) => e.toJson()).toList()),
    );
  }

  Future<List<QueuedUpload>> getUploadQueue() async {
    final raw = (await _prefs).getString(_kUploadQueue);
    if (raw == null || raw.isEmpty) return [];
    final list = jsonDecode(raw) as List<dynamic>;
    return list
        .map((e) => QueuedUpload.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> removeQueuedUpload(String id) async {
    final cur = await getUploadQueue();
    cur.removeWhere((e) => e.id == id);
    await (await _prefs).setString(
      _kUploadQueue,
      jsonEncode(cur.map((e) => e.toJson()).toList()),
    );
  }

  Future<void> setLastSync(String iso) async =>
      (await _prefs).setString(_kLastSync, iso);

  Future<String?> getLastSync() async => (await _prefs).getString(_kLastSync);
}
