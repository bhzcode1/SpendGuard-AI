import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Platform-backed encrypted storage abstraction for sensitive auth credentials.
abstract class TokenStorage {
  Future<void> saveTokens(String accessToken, String refreshToken);
  Future<String?> getAccessToken();
  Future<String?> getRefreshToken();
  Future<void> clearTokens();
}

/// Uses Android Keystore / EncryptedSharedPreferences and iOS Keychain.
class PlatformSecureTokenStorage implements TokenStorage {
  static const _kAccess = 'sg_access_token';
  static const _kRefresh = 'sg_refresh_token';

  final FlutterSecureStorage _storage;

  PlatformSecureTokenStorage({FlutterSecureStorage? storage})
      : _storage = storage ??
            const FlutterSecureStorage(
              aOptions: AndroidOptions(encryptedSharedPreferences: true),
              iOptions: IOSOptions(accessibility: KeychainAccessibility.first_unlock_this_device),
            );

  @override
  Future<void> saveTokens(String accessToken, String refreshToken) async {
    await _storage.write(key: _kAccess, value: accessToken);
    await _storage.write(key: _kRefresh, value: refreshToken);
  }

  @override
  Future<String?> getAccessToken() => _storage.read(key: _kAccess);

  @override
  Future<String?> getRefreshToken() => _storage.read(key: _kRefresh);

  @override
  Future<void> clearTokens() async {
    await _storage.delete(key: _kAccess);
    await _storage.delete(key: _kRefresh);
  }
}

/// In-memory TokenStorage used exclusively for deterministic automated tests.
class InMemoryTokenStorage implements TokenStorage {
  String? _access;
  String? _refresh;

  @override
  Future<void> saveTokens(String accessToken, String refreshToken) async {
    _access = accessToken;
    _refresh = refreshToken;
  }

  @override
  Future<String?> getAccessToken() async => _access;

  @override
  Future<String?> getRefreshToken() async => _refresh;

  @override
  Future<void> clearTokens() async {
    _access = null;
    _refresh = null;
  }
}
