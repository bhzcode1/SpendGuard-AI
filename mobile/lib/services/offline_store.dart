import 'package:shared_preferences/shared_preferences.dart';

import '../models/models.dart';
import 'local_database.dart';
import 'secure_token_storage.dart';

/// Unified offline-first vault facade:
/// - Sensitive tokens -> platform secure storage (Keystore / Keychain)
/// - Structured records & queues -> SQLite (ACID, indexed, searchable offline)
/// - Non-sensitive prefs (API URL, last sync cursor) -> SharedPreferences
class OfflineStore {
  static const _kApiBase = 'sg_api_base';
  static const _kLastSync = 'sg_last_sync';

  final TokenStorage tokenStorage;
  final LocalDatabase db;

  OfflineStore({TokenStorage? tokenStorage, LocalDatabase? db})
      : tokenStorage = tokenStorage ?? PlatformSecureTokenStorage(),
        db = db ?? LocalDatabase();

  Future<SharedPreferences> get _prefs => SharedPreferences.getInstance();

  Future<void> saveTokens(String access, String refresh) =>
      tokenStorage.saveTokens(access, refresh);

  Future<String?> getAccessToken() => tokenStorage.getAccessToken();
  Future<String?> getRefreshToken() => tokenStorage.getRefreshToken();

  Future<void> clearSession() async {
    await tokenStorage.clearTokens();
    await db.clearAll();
    final p = await _prefs;
    await p.remove(_kLastSync);
  }

  Future<String> getApiBase() async {
    final saved = (await _prefs).getString(_kApiBase);
    return saved?.isNotEmpty == true ? saved! : 'http://10.0.2.2:8000/api/v1';
  }

  Future<void> setApiBase(String url) async =>
      (await _prefs).setString(_kApiBase, url.trim());

  Future<void> cacheReceipts(List<ReceiptRecord> items) => db.upsertReceipts(items);

  Future<List<ReceiptRecord>> getCachedReceipts({String? query}) =>
      db.getReceipts(query: query);

  Future<void> cacheProducts(List<ProductRecord> items) => db.upsertProducts(items);

  Future<List<ProductRecord>> getCachedProducts() => db.getProducts();

  Future<void> enqueueUpload(QueuedUpload item) => db.enqueueUpload(item);

  Future<List<QueuedUpload>> getUploadQueue() => db.getUploadQueue();

  Future<void> removeQueuedUpload(String id) => db.removeQueuedUpload(id);

  Future<void> enqueueMutation(Map<String, dynamic> mutation) =>
      db.enqueueMutation(mutation);

  Future<List<Map<String, dynamic>>> getMutationQueue() => db.getMutationQueue();

  Future<void> removeQueuedMutation(String id) => db.removeQueuedMutation(id);

  Future<void> setLastSync(String iso) async =>
      (await _prefs).setString(_kLastSync, iso);

  Future<String?> getLastSync() async => (await _prefs).getString(_kLastSync);
}
