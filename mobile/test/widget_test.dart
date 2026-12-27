import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:spendguard_mobile/main.dart';
import 'package:spendguard_mobile/models/models.dart';
import 'package:spendguard_mobile/services/api_client.dart';
import 'package:spendguard_mobile/services/local_database.dart';
import 'package:spendguard_mobile/services/offline_store.dart';
import 'package:spendguard_mobile/services/secure_token_storage.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  sqfliteFfiInit();

  OfflineStore makeTestStore() {
    return OfflineStore(
      tokenStorage: InMemoryTokenStorage(),
      db: LocalDatabase(factory: databaseFactoryFfi, customPath: inMemoryDatabasePath),
    );
  }

  test('SQLite LocalDatabase persists, searches offline, and deduplicates queued uploads', () async {
    SharedPreferences.setMockInitialValues({});
    final store = makeTestStore();

    final r = ReceiptRecord.fromJson({
      'id': 'rec-1',
      'original_filename': 'laptop.pdf',
      'status': 'ready',
      'doc_type': 'purchase',
      'merchant_name': 'Amazon',
      'invoice_number': 'AMZ-101',
      'currency': 'INR',
      'total_amount': '118000.00',
      'category': 'Electronics',
      'overall_confidence': 0.94,
      'needs_review': false,
      'is_verified': true,
      'is_duplicate': false,
      'sync_version': 2,
    });
    await store.cacheReceipts([r]);
    expect((await store.getCachedReceipts()).length, 1);
    expect((await store.getCachedReceipts(query: 'AMZ-101')).first.merchantName, 'Amazon');
    expect((await store.getCachedReceipts(query: 'Nonexistent')), isEmpty);

    const q = QueuedUpload(
      id: 'q1',
      filePath: '/tmp/receipt.jpg',
      filename: 'receipt.jpg',
      docType: 'purchase',
      createdAt: '2026-12-27T00:00:00Z',
    );
    await store.enqueueUpload(q);
    await store.enqueueUpload(q); // Duplicate enqueue MUST be ignored idempotently
    expect((await store.getUploadQueue()).length, 1);
    await store.removeQueuedUpload('q1');
    expect((await store.getUploadQueue()).isEmpty, true);
    await store.db.close();
  });

  test('ApiClient coalesces parallel 401 refresh calls and revokes server token on logout', () async {
    SharedPreferences.setMockInitialValues({});
    final store = makeTestStore();
    await store.saveTokens('expired-access', 'refresh-v1');

    int refreshCalls = 0;
    bool logoutCalled = false;

    final mockHttp = MockClient((req) async {
      if (req.url.path.endsWith('/auth/refresh')) {
        refreshCalls++;
        await Future<void>.delayed(const Duration(milliseconds: 20));
        return http.Response(
          jsonEncode({'access_token': 'fresh-access', 'refresh_token': 'refresh-v2'}),
          200,
        );
      }
      if (req.url.path.endsWith('/auth/logout')) {
        logoutCalled = true;
        return http.Response('', 204);
      }
      if (req.headers['Authorization'] != 'Bearer fresh-access') {
        return http.Response(jsonEncode({'detail': 'Token expired'}), 401);
      }
      if (req.url.path.endsWith('/receipts')) {
        return http.Response(jsonEncode({'items': [], 'total': 0}), 200);
      }
      if (req.url.path.endsWith('/products')) {
        return http.Response(jsonEncode([]), 200);
      }
      return http.Response('{}', 200);
    });

    final api = ApiClient(store: store, client: mockHttp);
    await Future.wait([api.fetchReceipts(), api.fetchProducts()]);
    expect(refreshCalls, 1); // Single-flight refresh lock prevented token family reuse!
    expect(await store.getAccessToken(), 'fresh-access');
    expect(await store.getRefreshToken(), 'refresh-v2');

    await api.logout();
    expect(logoutCalled, true);
    expect(await store.getAccessToken(), isNull);
    expect(await store.getRefreshToken(), isNull);
    await store.db.close();
  });

  testWidgets('SpendGuardApp renders auth screen when signed out', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final store = makeTestStore();
    await tester.pumpWidget(SpendGuardApp(store: store));
    await tester.pumpAndSettle();
    expect(find.text('SpendGuard AI'), findsOneWidget);
    expect(find.text('Sign in'), findsOneWidget);
    await store.db.close();
  });
}
