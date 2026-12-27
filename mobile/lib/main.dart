import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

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
  const SpendGuardApp({super.key});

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
      home: const AppRoot(),
    );
  }
}

class AppRoot extends StatefulWidget {
  const AppRoot({super.key});

  @override
  State<AppRoot> createState() => _AppRootState();
}

class _AppRootState extends State<AppRoot> {
  final OfflineStore _store = OfflineStore();
  late final ApiClient _api = ApiClient(store: _store);

  bool _booting = true;
  bool _authenticated = false;
  int _tab = 0;
  bool _offline = false;
  bool _syncing = false;
  List<ReceiptRecord> _receipts = [];
  List<ProductRecord> _products = [];
  int _queuedCount = 0;
  String? _lastSync;
  String _search = '';

  @override
  void initState() {
    super.initState();
    _bootstrap();
  }

  Future<void> _bootstrap() async {
    final token = await _store.getAccessToken();
    final cachedR = await _store.getCachedReceipts();
    final cachedP = await _store.getCachedProducts();
    final queue = await _store.getUploadQueue();
    final last = await _store.getLastSync();
    if (!mounted) return;
    setState(() {
      _authenticated = token != null && token.isNotEmpty;
      _receipts = cachedR;
      _products = cachedP;
      _queuedCount = queue.length;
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
      final recs = await _api.fetchReceipts();
      final prods = await _api.fetchProducts();
      final q = await _store.getUploadQueue();
      final last = await _store.getLastSync();
      if (!mounted) return;
      setState(() {
        _receipts = recs;
        _products = prods;
        _queuedCount = q.length;
        _lastSync = last;
        _offline = false;
      });
    } catch (_) {
      final q = await _store.getUploadQueue();
      if (!mounted) return;
      setState(() {
        _offline = true;
        _queuedCount = q.length;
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
    await _store.clearSession();
    if (!mounted) return;
    setState(() {
      _authenticated = false;
      _receipts = [];
      _products = [];
      _queuedCount = 0;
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
                        ? 'Offline ($_queuedCount)'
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
    final totalSpend = _receipts.fold<double>(0, (s, r) => s + (r.totalAmount ?? 0));
    final warranties = _receipts.where((r) => r.warrantyExpiry != null).length;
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
            ..._receipts.take(6).map((r) => _receiptTile(r)),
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
        Card(
          elevation: 0,
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Offline Sync Status', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                const SizedBox(height: 8),
                Text('Queued uploads: $_queuedCount'),
                Text('Cached receipts: ${_receipts.length}'),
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
          label: const Text('Sign out & clear local cache'),
        ),
      ],
    );
  }
}

class AuthScreen extends StatefulWidget {
  final ApiClient api;
  final OfflineStore store;
  final VoidCallback onSignedIn;

  const AuthScreen({super.key, required this.api, required this.store, required this.onSignedIn});

  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  bool _register = false;
  bool _busy = false;
  String? _error;
  final _name = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();

  Future<void> _submit() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      if (_register) {
        await widget.api.register(_name.text.trim(), _email.text.trim(), _password.text);
      } else {
        await widget.api.login(_email.text.trim(), _password.text);
      }
      widget.onSignedIn();
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Icon(Icons.shield_outlined, size: 48, color: _primaryEmerald),
                const SizedBox(height: 12),
                Text(
                  'SpendGuard AI',
                  textAlign: TextAlign.center,
                  style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700),
                ),
                const SizedBox(height: 6),
                const Text(
                  'Personal Purchase Intelligence Vault',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: Color(0xFF526059)),
                ),
                const SizedBox(height: 28),
                if (_error != null)
                  Container(
                    padding: const EdgeInsets.all(12),
                    margin: const EdgeInsets.only(bottom: 12),
                    decoration: BoxDecoration(color: const Color(0xFFFEF0EE), borderRadius: BorderRadius.circular(8)),
                    child: Text(_error!, style: const TextStyle(color: Color(0xFFB42318))),
                  ),
                if (_register) ...[
                  TextField(
                    controller: _name,
                    decoration: const InputDecoration(labelText: 'Full name', border: OutlineInputBorder()),
                  ),
                  const SizedBox(height: 12),
                ],
                TextField(
                  controller: _email,
                  keyboardType: TextInputType.emailAddress,
                  decoration: const InputDecoration(labelText: 'Email', border: OutlineInputBorder()),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _password,
                  obscureText: true,
                  decoration: const InputDecoration(labelText: 'Password', border: OutlineInputBorder()),
                ),
                const SizedBox(height: 18),
                FilledButton(
                  onPressed: _busy ? null : _submit,
                  child: Text(_busy ? 'Please wait...' : (_register ? 'Create account' : 'Sign in')),
                ),
                TextButton(
                  onPressed: () => setState(() => _register = !_register),
                  child: Text(_register ? 'Already have an account? Sign in' : 'New here? Create account'),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class AskIntelligenceScreen extends StatefulWidget {
  final ApiClient api;
  const AskIntelligenceScreen({super.key, required this.api});

  @override
  State<AskIntelligenceScreen> createState() => _AskIntelligenceScreenState();
}

class _AskIntelligenceScreenState extends State<AskIntelligenceScreen> {
  final _ctrl = TextEditingController();
  bool _busy = false;
  final List<IntelligenceAnswer> _answers = [];

  Future<void> _ask(String q) async {
    if (q.trim().isEmpty) return;
    setState(() => _busy = true);
    try {
      final ans = await widget.api.askQuestion(q.trim());
      setState(() {
        _answers.insert(0, ans);
        _ctrl.clear();
      });
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Query failed: $e')));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Row(
          children: [
            Expanded(
              child: TextField(
                controller: _ctrl,
                decoration: const InputDecoration(
                  hintText: 'Where did I buy my laptop?',
                  border: OutlineInputBorder(),
                  filled: true,
                  fillColor: Colors.white,
                ),
                onSubmitted: _ask,
              ),
            ),
            const SizedBox(width: 8),
            FilledButton(
              onPressed: _busy ? null : () => _ask(_ctrl.text),
              child: const Text('Ask'),
            ),
          ],
        ),
        const SizedBox(height: 10),
        Wrap(
          spacing: 8,
          children: [
            'Warranties expiring soon',
            'Purchases from Amazon',
            'Total electronics spend this year',
          ].map((q) => ActionChip(label: Text(q), onPressed: () => _ask(q))).toList(),
        ),
        const SizedBox(height: 16),
        ..._answers.map(
          (a) => Card(
            elevation: 0,
            margin: const EdgeInsets.only(bottom: 10),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(10),
              side: const BorderSide(color: Color(0xFFE1E5DE)),
            ),
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(a.question, style: const TextStyle(fontWeight: FontWeight.w700)),
                  const SizedBox(height: 6),
                  Text(a.answer),
                  const SizedBox(height: 6),
                  Text('${a.latencyMs} ms · ${a.tokensUsed} tokens', style: const TextStyle(fontSize: 11.5, color: Color(0xFF728079))),
                ],
              ),
            ),
          ),
        ),
      ],
    );
  }
}
