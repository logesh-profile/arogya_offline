import 'package:flutter/material.dart';
import '../services/guardian_api.dart';

class PairUserScreen extends StatefulWidget {
  final GuardianApiClient api;
  final VoidCallback onLinked;
  final VoidCallback? onSignOut;

  const PairUserScreen({
    super.key,
    required this.api,
    required this.onLinked,
    this.onSignOut,
  });

  @override
  State<PairUserScreen> createState() => _PairUserScreenState();
}

class _PairUserScreenState extends State<PairUserScreen> {
  final _codeCtrl = TextEditingController();
  bool _busy = false;
  String? _errorMsg;

  @override
  void dispose() {
    _codeCtrl.dispose();
    super.dispose();
  }

  Future<void> _submitCode() async {
    final code = _codeCtrl.text.trim();
    if (code.length < 6) {
      setState(() => _errorMsg = 'Enter the 6-digit one-time pairing code.');
      return;
    }
    setState(() {
      _busy = true;
      _errorMsg = null;
    });
    try {
      await widget.api.linkUserWithCode(code);
      if (mounted) widget.onLinked();
    } catch (e) {
      if (mounted) {
        setState(() => _errorMsg = e.toString().replaceFirst('Exception: ', ''));
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('One-Time Pairing'),
        actions: [
          if (widget.onSignOut != null)
            IconButton(
              icon: const Icon(Icons.logout),
              onPressed: widget.onSignOut,
            ),
        ],
      ),
      body: SafeArea(
        child: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 400),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Icon(Icons.link_rounded, size: 46, color: Colors.amberAccent),
                  const SizedBox(height: 14),
                  const Text(
                    'Link With User App Once',
                    textAlign: TextAlign.center,
                    style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 8),
                  const Text(
                    'In Arogya Companion -> Menu -> Link Guardian (1-Time Code), generate the 6-digit code and enter it here.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: Colors.white60, fontSize: 13),
                  ),
                  const SizedBox(height: 20),
                  TextField(
                    controller: _codeCtrl,
                    keyboardType: TextInputType.number,
                    maxLength: 6,
                    textAlign: TextAlign.center,
                    style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w700, letterSpacing: 6),
                    decoration: const InputDecoration(
                      hintText: '000000',
                      counterText: '',
                      border: OutlineInputBorder(),
                    ),
                  ),
                  if (_errorMsg != null) ...[
                    const SizedBox(height: 10),
                    Text(_errorMsg!, textAlign: TextAlign.center, style: const TextStyle(color: Colors.redAccent)),
                  ],
                  const SizedBox(height: 18),
                  FilledButton(
                    onPressed: _busy ? null : _submitCode,
                    style: FilledButton.styleFrom(padding: const EdgeInsets.symmetric(vertical: 15)),
                    child: _busy
                        ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                        : const Text('Connect & View Reports'),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
