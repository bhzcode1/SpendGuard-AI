import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:spendguard_mobile/main.dart';
import 'package:spendguard_mobile/models/models.dart';
import 'package:spendguard_mobile/services/offline_store.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('ReceiptRecord and ProductRecord JSON round-trip accurately', () {
    final r = ReceiptRecord.fromJson({
      'id': 'rec-1',
      'original_filename': 'laptop.pdf',
      'status': 'ready',
      'doc_type': 'purchase',
      'merchant_name': 'Amazon',
      'currency': 'INR',
      'total_amount': '118000.00',
      'category': 'Electronics',
      'overall_confidence': 0.94,
      'needs_review': false,
      'is_verified': true,
      'is_duplicate': false,
      'sync_version': 2,
    });
    final roundTrip = ReceiptRecord.fromJson(r.toJson());
    expect(roundTrip.merchantName, 'Amazon');
    expect(roundTrip.totalAmount, 118000.0);
    expect(roundTrip.isVerified, true);
    expect(roundTrip.syncVersion, 2);
  });

  test('OfflineStore queues and removes offline uploads', () async {
    SharedPreferences.setMockInitialValues({});
    final store = OfflineStore();
    await store.enqueueUpload(
      const QueuedUpload(
        id: 'q1',
        filePath: '/tmp/receipt.jpg',
        filename: 'receipt.jpg',
        docType: 'purchase',
        createdAt: '2026-12-27T00:00:00Z',
      ),
    );
    expect((await store.getUploadQueue()).length, 1);
    await store.removeQueuedUpload('q1');
    expect((await store.getUploadQueue()).isEmpty, true);
  });

  testWidgets('SpendGuardApp renders auth screen when signed out', (tester) async {
    SharedPreferences.setMockInitialValues({});
    await tester.pumpWidget(const SpendGuardApp());
    await tester.pumpAndSettle();
    expect(find.text('SpendGuard AI'), findsOneWidget);
    expect(find.text('Sign in'), findsOneWidget);
  });
}
