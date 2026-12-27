import 'package:flutter/material.dart';

import '../../models/models.dart';
import '../../services/api_client.dart';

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

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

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
            'How much GST did I pay this year?',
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
