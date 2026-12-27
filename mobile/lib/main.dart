import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import 'features/auth/auth_screen.dart';
import 'features/intelligence/ask_screen.dart';
import 'models/models.dart';
import 'services/api_client.dart';
import 'services/offline_store.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const SpendGuardApp());
}

const _primaryEmerald = Color(0xFF0B5D4B);
const _surfaceBg = Color(0xFFF6F7F4);

class SpendGuardApp extends StatelessWidget {
  final OfflineStore? store;
  const SpendGuardApp({super.key, this.store});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'SpendGuard AI',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        colorScheme: ColorScheme.fromSeed(
          seedColor: _primaryEmerald,
          primary: _primaryEmerald,
          surface: Colors.white,
        ),
        scaffoldBackgroundColor: _surfaceBg,
        appBarTheme: const AppBarTheme(
          backgroundColor: Colors.white,
          surfaceTintColor: Colors.transparent,
          elevation: 0,
          foregroundColor: Color(0xFF141B18),
        ),
      ),
      home: AppRoot(store: store),
    );
  }
}

class AppRoot extends StatefulWidget {
  final OfflineStore? store;
  const AppRoot({super.key, this.store});

  @override
  State<AppRoot> createState() => _AppRootState();
}

class _AppRootState extends State<AppRoot> {
  late final OfflineStore _store = widget.store ?? OfflineStore();
  late final ApiClient _api = ApiClient(store: _store);

  bool _booting = true;
  bool _authenticated = false;
  int _tab = 0;
  bool _offline = false;
  bool _syncing = false;
  List<ReceiptRecord> _receipts = [];
  List<ProductRecord> _products = [];
  List<Map<String, dynamic>> _conflicts = [];
  int _queuedCount = 0;
  int _mutationCount = 0;
  String? _lastSync;
  String _search = '';

  @override
  void initState() {
    super.initState();
    _bootstrap();
  }

  Future<void> _bootstrap() async {
    final token = await _store.getAccessToken();
    final hasSession = token != null && token.isNotEmpty;
    List<ReceiptRecord> cachedR = [];
    List<ProductRecord> cachedP = [];
    int qLen = 0;
    int mLen = 0;
    if (hasSession) {
      try {
        cachedR = await _store.getCachedReceipts();
        cachedP = await _store.getCachedProducts();
        qLen = (await _store.getUploadQueue()).length;
        mLen = (await _store.getMutationQueue()).length;
      } catch (_) {
        // Proceed cleanly to online sync
      }
    }
    final last = await _store.getLastSync();
    if (!mounted) return;
    setState(() {
      _authenticated = hasSession;
      _receipts = cachedR;
      _products = cachedP;
      _queuedCount = qLen;
      _mutationCount = mLen;
      _lastSync = last;
      _booting = false;
    });
    if (_authenticated) {
      await _syncAll();
    }
  }

  Future<void> _syncAll() async {
    setState(() => _syncing = true);
    try {
      await _api.flushUploadQueue();
      await _api.pushMutations();
      final recs = await _api.fetchReceipts();
      final prods = await _api.fetchProducts();
      final conflicts = await _api.fetchConflicts();
      final q = await _store.getUploadQueue();
      final m = await _store.getMutationQueue();
      final last = await _store.getLastSync();
      if (!mounted) return;
      setState(() {
        _receipts = recs;
        _products = prods;
        _conflicts = conflicts;
        _queuedCount = q.length;
        _mutationCount = m.length;
        _lastSync = last;
        _offline = false;
      });
    } catch (_) {
      final q = await _store.getUploadQueue();
      final m = await _store.getMutationQueue();
      if (!mounted) return;
      setState(() {
        _offline = true;
        _queuedCount = q.length;
        _mutationCount = m.length;
      });
    } finally {
      if (mounted) setState(() => _syncing = false);
    }
  }

  Future<void> _handleScan({required bool camera}) async {
    final picker = ImagePicker();
    final picked = await picker.pickImage(
      source: camera ? ImageSource.camera : ImageSource.gallery,
      imageQuality: 90,
    );
    if (picked == null) return;
    await _uploadOrQueue(picked.path, picked.name);
  }

  Future<void> _handlePickPdf() async {
    final res = await FilePicker.platform.pickFiles(
      type: FileType.custom,
      allowedExtensions: ['pdf', 'jpg', 'jpeg', 'png', 'webp', 'eml', 'txt'],
    );
    if (res == null || res.files.isEmpty || res.files.first.path == null) return;
    final f = res.files.first;
    await _uploadOrQueue(f.path!, f.name);
  }

  Future<void> _uploadOrQueue(String path, String filename) async {
    try {
      final rec = await _api.uploadReceiptFile(
        filePath: path,
        filename: filename,
        idempotencyKey: 'mob-${DateTime.now().microsecondsSinceEpoch}',
      );
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Extracted ${rec.merchantName ?? filename}')),
      );
      await _syncAll();
    } catch (_) {
      final qItem = QueuedUpload(
        id: DateTime.now().microsecondsSinceEpoch.toString(),
        filePath: path,
        filename: filename,
        docType: 'purchase',
        createdAt: DateTime.now().toUtc().toIso8601String(),
      );
      await _store.enqueueUpload(qItem);
      final q = await _store.getUploadQueue();
      if (!mounted) return;
      setState(() {
        _offline = true;
        _queuedCount = q.length;
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Saved "$filename" offline — will sync on reconnect.')),
      );
    }
  }

  Future<void> _logout() async {
    await _api.logout();
    if (!mounted) return;
    setState(() {
      _authenticated = false;
      _receipts = [];
      _products = [];
      _conflicts = [];
      _queuedCount = 0;
      _mutationCount = 0;
    });
  }

  @override
  Widget build(BuildContext context) {
    if (_booting) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    if (!_authenticated) {
      return AuthScreen(
        api: _api,
        store: _store,
        onSignedIn: () {
          setState(() => _authenticated = true);
          _syncAll();
        },
      );
    }

    final filtered = _receipts.where((r) {
      if (_search.trim().isEmpty) return true;
      final q = _search.toLowerCase();
      return (r.merchantName ?? '').toLowerCase().contains(q) ||
          (r.invoiceNumber ?? '').toLowerCase().contains(q) ||
          r.category.toLowerCase().contains(q) ||
          r.originalFilename.toLowerCase().contains(q);
    }).toList();

    final pages = [
      _buildDashboard(),
      _buildReceipts(filtered),
      _buildProducts(),
      AskIntelligenceScreen(api: _api),
      _buildSettings(),
    ];

    return Scaffold(
      appBar: AppBar(
        title: const Text('SpendGuard AI', style: TextStyle(fontWeight: FontWeight.w700)),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 8),
            child: Chip(
              avatar: Icon(
                _offline ? Icons.cloud_off : Icons.cloud_done_outlined,
                size: 16,
                color: _offline ? Colors.amber.shade800 : _primaryEmerald,
              ),
              label: Text(
                _syncing
                    ? 'Syncing'
                    : _offline
                        ? 'Offline (${_queuedCount + _mutationCount})'
                        : 'Synced',
                style: const TextStyle(fontSize: 12),
              ),
              visualDensity: VisualDensity.compact,
            ),
          ),
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _syncing ? null : _syncAll,
            tooltip: 'Sync now',
          ),
        ],
      ),
      body: pages[_tab],
      floatingActionButton: _tab <= 1
          ? FloatingActionButton.extended(
              backgroundColor: _primaryEmerald,
              foregroundColor: Colors.white,
              onPressed: _showScanSheet,
              icon: const Icon(Icons.document_scanner_outlined),
              label: const Text('Scan'),
            )
          : null,
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (idx) => setState(() => _tab = idx),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home), label: 'Home'),
          NavigationDestination(icon: Icon(Icons.receipt_long_outlined), selectedIcon: Icon(Icons.receipt_long), label: 'Receipts'),
          NavigationDestination(icon: Icon(Icons.inventory_2_outlined), selectedIcon: Icon(Icons.inventory_2), label: 'Products'),
          NavigationDestination(icon: Icon(Icons.auto_awesome_outlined), selectedIcon: Icon(Icons.auto_awesome), label: 'Ask AI'),
          NavigationDestination(icon: Icon(Icons.settings_outlined), selectedIcon: Icon(Icons.settings), label: 'Settings'),
        ],
      ),
    );
  }

  void _showScanSheet() {
    showModalBottomSheet<void>(
      context: context,
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              leading: const Icon(Icons.camera_alt_outlined),
              title: const Text('Scan receipt with camera'),
              onTap: () {
                Navigator.pop(ctx);
                _handleScan(camera: true);
              },
            ),
            ListTile(
              leading: const Icon(Icons.photo_library_outlined),
              title: const Text('Choose photo from gallery'),
              onTap: () {
                Navigator.pop(ctx);
                _handleScan(camera: false);
              },
            ),
            ListTile(
              leading: const Icon(Icons.picture_as_pdf_outlined),
              title: const Text('Upload PDF or EML invoice'),
              onTap: () {
                Navigator.pop(ctx);
                _handlePickPdf();
              },
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildDashboard() {
    final active = _receipts.where((r) => !r.isDuplicate).toList();
    final totalSpend = active.fold<double>(0, (s, r) => s + (r.totalAmount ?? 0));
    final warranties = active.where((r) => r.warrantyExpiry != null).length;
    final reviewCount = _receipts.where((r) => r.needsReview).length;

    return RefreshIndicator(
      onRefresh: _syncAll,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Row(
            children: [
              Expanded(child: _kpiCard('Total Spend', '₹${totalSpend.toStringAsFixed(0)}', '${_receipts.length} invoices')),
              const SizedBox(width: 12),
              Expanded(child: _kpiCard('Warranties', '$warranties', '$reviewCount to review')),
            ],
          ),
          const SizedBox(height: 16),
          const Text('Recent Purchases', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          if (_receipts.isEmpty)
            const Card(
              child: Padding(
                padding: EdgeInsets.all(24),
                child: Text('No receipts yet. Tap Scan to capture your first invoice.'),
              ),
            )
          else
            ..._receipts.take(6).map(_receiptTile),
        ],
      ),
    );
  }

  Widget _kpiCard(String label, String value, String sub) {
    return Card(
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: const BorderSide(color: Color(0xFFE1E5DE)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label, style: const TextStyle(color: Color(0xFF526059), fontSize: 12.5)),
            const SizedBox(height: 6),
            Text(value, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Text(sub, style: const TextStyle(color: Color(0xFF728079), fontSize: 12)),
          ],
        ),
      ),
    );
  }

  Widget _receiptTile(ReceiptRecord r) {
    return Card(
      elevation: 0,
      margin: const EdgeInsets.only(bottom: 8),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(10),
        side: const BorderSide(color: Color(0xFFE1E5DE)),
      ),
      child: ListTile(
        title: Text(r.merchantName ?? r.originalFilename, style: const TextStyle(fontWeight: FontWeight.w600)),
        subtitle: Text('${r.purchaseDate ?? 'Undated'} · ${r.category}${r.isDuplicate ? ' · Duplicate' : ''}'),
        trailing: Text(
          r.totalAmount != null ? '${r.currency} ${r.totalAmount!.toStringAsFixed(0)}' : '—',
          style: const TextStyle(fontWeight: FontWeight.w700),
        ),
        onTap: () => showDialog<void>(
          context: context,
          builder: (ctx) => AlertDialog(
            title: Text(r.merchantName ?? r.originalFilename),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Invoice #: ${r.invoiceNumber ?? '—'}'),
                Text('Date: ${r.purchaseDate ?? '—'}'),
                if (r.merchantGstin != null) Text('GSTIN: ${r.merchantGstin} (${r.gstinValid == true ? 'valid' : 'check'})'),
                if (r.taxTotal != null) Text('Tax/GST: ${r.currency} ${r.taxTotal!.toStringAsFixed(2)}'),
                Text('Total: ${r.totalAmount != null ? '${r.currency} ${r.totalAmount!.toStringAsFixed(2)}' : '—'}'),
                if (r.serialNumber != null) Text('Serial: ${r.serialNumber}'),
                if (r.warrantyExpiry != null) Text('Warranty ends: ${r.warrantyExpiry}'),
                if (r.returnDeadline != null) Text('Return by: ${r.returnDeadline}'),
                Text('Confidence: ${(r.overallConfidence * 100).round()}% · v${r.syncVersion}'),
              ],
            ),
            actions: [TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close'))],
          ),
        ),
      ),
    );
  }

  Widget _buildReceipts(List<ReceiptRecord> items) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(12),
          child: TextField(
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.search),
              hintText: 'Search merchant, invoice #, category...',
              border: OutlineInputBorder(),
              filled: true,
              fillColor: Colors.white,
            ),
            onChanged: (v) => setState(() => _search = v),
          ),
        ),
        Expanded(
          child: RefreshIndicator(
            onRefresh: _syncAll,
            child: ListView(
              padding: const EdgeInsets.symmetric(horizontal: 12),
              children: items.map(_receiptTile).toList(),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildProducts() {
    if (_products.isEmpty) {
      return const Center(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Text('No tracked products yet. Link receipts on web or mobile to track warranties and repairs.'),
        ),
      );
    }
    return ListView.builder(
      padding: const EdgeInsets.all(12),
      itemCount: _products.length,
      itemBuilder: (ctx, i) {
        final p = _products[i];
        return Card(
          elevation: 0,
          margin: const EdgeInsets.only(bottom: 10),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(10),
            side: const BorderSide(color: Color(0xFFE1E5DE)),
          ),
          child: ListTile(
            leading: const CircleAvatar(
              backgroundColor: Color(0xFFE6F2EE),
              child: Icon(Icons.devices_other, color: _primaryEmerald),
            ),
            title: Text(p.name, style: const TextStyle(fontWeight: FontWeight.w600)),
            subtitle: Text(
              '${p.merchantName ?? p.category}'
              '${p.warrantyExpiry != null ? ' · Warranty ${p.warrantyExpiry}' : ''}'
              '${p.totalRepairCost > 0 ? '\nRepairs: ${p.currency} ${p.totalRepairCost.toStringAsFixed(0)}' : ''}',
            ),
            trailing: Text(
              p.purchasePrice != null ? '${p.currency} ${p.purchasePrice!.toStringAsFixed(0)}' : '—',
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
          ),
        );
      },
    );
  }

  Widget _buildSettings() {
    final urlCtrl = TextEditingController();
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (_conflicts.isNotEmpty) ...[
          Card(
            elevation: 0,
            color: const Color(0xFFFEF3E2),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('Sync Conflicts (${_conflicts.length})', style: const TextStyle(fontWeight: FontWeight.w700)),
                  const SizedBox(height: 8),
                  ..._conflicts.map((c) => Row(
                        children: [
                          Expanded(child: Text('${c['entity_type']} v${c['base_version']} vs v${c['server_version']}')),
                          TextButton(
                            onPressed: () async {
                              await _api.resolveConflict(c['id'] as String, 'keep_server');
                              await _syncAll();
                            },
                            child: const Text('Server'),
                          ),
                          FilledButton(
                            onPressed: () async {
                              await _api.resolveConflict(c['id'] as String, 'keep_client');
                              await _syncAll();
                            },
                            child: const Text('Mine'),
                          ),
                        ],
                      )),
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),
        ],
        Card(
          elevation: 0,
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Offline Vault & Sync Status', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                const SizedBox(height: 8),
                Text('Queued uploads: $_queuedCount'),
                Text('Pending offline edits: $_mutationCount'),
                Text('Cached receipts (SQLite): ${_receipts.length}'),
                Text('Last sync: ${_lastSync ?? 'Never'}'),
                const SizedBox(height: 12),
                FilledButton.icon(
                  onPressed: _syncing ? null : _syncAll,
                  icon: const Icon(Icons.sync),
                  label: const Text('Synchronize now'),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          elevation: 0,
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Backend API URL', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                const SizedBox(height: 8),
                TextField(
                  controller: urlCtrl,
                  decoration: const InputDecoration(
                    hintText: 'https://api.yourdomain.com/api/v1',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 8),
                OutlinedButton(
                  onPressed: () async {
                    if (urlCtrl.text.trim().isNotEmpty) {
                      await _store.setApiBase(urlCtrl.text.trim());
                      if (!mounted) return;
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(content: Text('API endpoint updated')),
                      );
                    }
                  },
                  child: const Text('Save endpoint'),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 16),
        OutlinedButton.icon(
          onPressed: _logout,
          icon: const Icon(Icons.logout),
          label: const Text('Sign out & wipe secure local vault'),
        ),
      ],
    );
  }
}
