import 'package:flutter/material.dart';
import '../services/api_client.dart';

class LoginScreen extends StatefulWidget {
  final UserApiClient api;
  final VoidCallback onAuthenticated;

  const LoginScreen({
    super.key,
    required this.api,
    required this.onAuthenticated,
  });

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _nameCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  late final TextEditingController _serverCtrl;
  bool _isSignup = false;
  bool _busy = false;
  bool _showServerBox = false;
  String? _selectedProfileId;
  String? _errorMsg;
  List<Map<String, dynamic>> _profiles = [];

  @override
  void initState() {
    super.initState();
    _serverCtrl = TextEditingController(text: widget.api.serverUrl);
    _loadProfiles();
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    _passCtrl.dispose();
    _serverCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadProfiles() async {
    try {
      final list = await widget.api.fetchProfiles();
      if (!mounted) return;
      setState(() {
        _profiles = list;
        _errorMsg = null;
      });
    } catch (_) {
      // Server may be offline or URL needs adjustment
    }
  }

  Future<void> _saveServerUrl() async {
    await widget.api.saveServerUrl(_serverCtrl.text);
    setState(() {
      _serverCtrl.text = widget.api.serverUrl;
      _showServerBox = false;
    });
    await _loadProfiles();
  }

  Future<void> _submit() async {
    final name = _nameCtrl.text.trim();
    final pass = _passCtrl.text;
    if (name.isEmpty) {
      setState(() => _errorMsg = 'Please enter your profile name.');
      return;
    }

    setState(() {
      _busy = true;
      _errorMsg = null;
    });

    try {
      await widget.api.saveServerUrl(_serverCtrl.text);
      if (_isSignup) {
        await widget.api.signup(name: name, password: pass);
      } else {
        await widget.api.login(
          name: name,
          password: pass,
          userId: _selectedProfileId,
        );
      }
      if (mounted) widget.onAuthenticated();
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
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 42,
                        height: 42,
                        decoration: BoxDecoration(
                          color: Colors.white10,
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: const Icon(Icons.favorite_rounded, color: Colors.white),
                      ),
                      const SizedBox(width: 12),
                      const Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text('Arogya', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
                            Text(
                              'Your private friend & companion',
                              style: TextStyle(fontSize: 12, color: Colors.white60),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ],
                        ),
                      ),
                      IconButton(
                        icon: const Icon(Icons.settings_ethernet_rounded),
                        tooltip: 'Server address',
                        onPressed: () => setState(() => _showServerBox = !_showServerBox),
                      ),
                    ],
                  ),
                  if (_showServerBox) ...[
                    const SizedBox(height: 16),
                    Container(
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(
                        color: const Color(0xFF151518),
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: Colors.white12),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text('Home Laptop Server URL', style: TextStyle(fontSize: 12, color: Colors.white70)),
                          const SizedBox(height: 8),
                          Row(
                            children: [
                              Expanded(
                                child: TextField(
                                  controller: _serverCtrl,
                                  decoration: const InputDecoration(
                                    isDense: true,
                                    hintText: 'https://your-tunnel.com or http://192.168.1.5:8010',
                                    border: OutlineInputBorder(),
                                  ),
                                ),
                              ),
                              const SizedBox(width: 8),
                              FilledButton(onPressed: _saveServerUrl, child: const Text('Save')),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ],
                  const SizedBox(height: 28),
                  Text(
                    _isSignup ? 'Create Your Space' : 'Welcome Back',
                    style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    _isSignup
                        ? 'Private chats saved directly on your home server.'
                        : 'Sign in privately to continue talking right where you left off.',
                    style: const TextStyle(color: Colors.white60, fontSize: 13),
                  ),
                  if (!_isSignup && _profiles.isNotEmpty) ...[
                    const SizedBox(height: 18),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: _profiles.map((p) {
                        final hasPw = p['has_password'] == true;
                        final dName = (p['display_name'] ?? 'User').toString();
                        final pid = p['id']?.toString();
                        final selected = _selectedProfileId == pid;
                        return ActionChip(
                          avatar: Icon(
                            hasPw ? Icons.lock_outline : Icons.person_outline,
                            size: 16,
                          ),
                          label: Text(dName),
                          backgroundColor: selected ? Colors.white24 : null,
                          onPressed: () {
                            setState(() {
                              _selectedProfileId = pid;
                              _nameCtrl.text = dName;
                              _errorMsg = null;
                            });
                            if (!hasPw) _submit();
                          },
                        );
                      }).toList(),
                    ),
                  ],
                  const SizedBox(height: 18),
                  TextField(
                    controller: _nameCtrl,
                    onChanged: (_) => _selectedProfileId = null,
                    decoration: InputDecoration(
                      labelText: _isSignup ? 'Preferred Name' : 'Profile Name',
                      border: const OutlineInputBorder(),
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: _passCtrl,
                    obscureText: true,
                    onSubmitted: (_) => _submit(),
                    decoration: InputDecoration(
                      labelText: _isSignup ? 'Password / PIN (optional)' : 'Password / PIN',
                      border: const OutlineInputBorder(),
                    ),
                  ),
                  if (_errorMsg != null) ...[
                    const SizedBox(height: 10),
                    Text(_errorMsg!, style: const TextStyle(color: Colors.redAccent, fontSize: 13)),
                  ],
                  const SizedBox(height: 18),
                  FilledButton(
                    onPressed: _busy ? null : _submit,
                    style: FilledButton.styleFrom(padding: const EdgeInsets.symmetric(vertical: 15)),
                    child: _busy
                        ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                        : Text(_isSignup ? 'Create Profile' : 'Sign In'),
                  ),
                  const SizedBox(height: 14),
                  TextButton(
                    onPressed: () => setState(() {
                      _isSignup = !_isSignup;
                      _errorMsg = null;
                      _selectedProfileId = null;
                    }),
                    child: Text(_isSignup ? 'Already have a profile? Sign In' : 'New here? Create Profile'),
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
