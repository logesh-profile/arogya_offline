import 'package:flutter/material.dart';
import '../services/guardian_api.dart';
import '../services/guardian_background_service.dart';

class GuardianLoginScreen extends StatefulWidget {
  final GuardianApiClient api;
  final VoidCallback onAuthenticated;

  const GuardianLoginScreen({
    super.key,
    required this.api,
    required this.onAuthenticated,
  });

  @override
  State<GuardianLoginScreen> createState() => _GuardianLoginScreenState();
}

class _GuardianLoginScreenState extends State<GuardianLoginScreen> {
  final _nameCtrl = TextEditingController();
  final _phoneCtrl = TextEditingController();
  final _emailCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  late final TextEditingController _serverCtrl;
  bool _isSignup = false;
  bool _busy = false;
  bool _showServerBox = false;
  String? _selectedGuardianId;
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
    _phoneCtrl.dispose();
    _emailCtrl.dispose();
    _passCtrl.dispose();
    _serverCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadProfiles() async {
    try {
      final list = await widget.api.fetchGuardianProfiles();
      if (!mounted) return;
      setState(() {
        _profiles = list;
        _errorMsg = null;
      });
    } catch (_) {}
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
    final phone = _phoneCtrl.text.trim();
    final email = _emailCtrl.text.trim();
    final pass = _passCtrl.text;

    if (_isSignup) {
      if (phone.isEmpty && name.isEmpty) {
        setState(() => _errorMsg = 'Please enter your Phone Number (or Guardian Name).');
        return;
      }
    } else if (name.isEmpty && _selectedGuardianId == null) {
      setState(() => _errorMsg = 'Please enter your Phone Number or Guardian Name.');
      return;
    }

    setState(() {
      _busy = true;
      _errorMsg = null;
    });

    try {
      await widget.api.saveServerUrl(_serverCtrl.text);
      if (_isSignup) {
        await widget.api.signup(
          name: name,
          phone: phone,
          email: email,
          password: pass,
        );
      } else {
        await widget.api.login(name: name, password: pass, guardianId: _selectedGuardianId);
      }
      await GuardianBackgroundService.syncPushToken(widget.api);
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
                          color: Colors.amber.withValues(alpha: 0.16),
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: const Icon(Icons.shield_outlined, color: Colors.amberAccent),
                      ),
                      const SizedBox(width: 12),
                      const Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text('Arogya Guardian', style: TextStyle(fontSize: 21, fontWeight: FontWeight.w700)),
                            Text(
                              'Live wellness trends & care reports',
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
                          const Text('Home Laptop Server URL (Tunnel or Wi-Fi)', style: TextStyle(fontSize: 12, color: Colors.white70)),
                          const SizedBox(height: 8),
                          Row(
                            children: [
                              Expanded(
                                child: TextField(
                                  controller: _serverCtrl,
                                  decoration: const InputDecoration(
                                    isDense: true,
                                    hintText: 'https://your-tunnel.com',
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
                    _isSignup ? 'Create Guardian Account' : 'Guardian Sign In',
                    style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 6),
                  const Text(
                    'Works from anywhere over 4G/5G or Wi-Fi to view real-time wellness analysis & alerts.',
                    style: TextStyle(color: Colors.white60, fontSize: 13),
                  ),
                  if (!_isSignup && _profiles.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: _profiles.map((p) {
                        final hasPw = p['has_password'] == true;
                        final dName = (p['display_name'] ?? 'Guardian').toString();
                        final gid = p['id']?.toString();
                        return ActionChip(
                          avatar: Icon(hasPw ? Icons.lock_outline : Icons.person_outline, size: 16),
                          label: Text(dName),
                          onPressed: () {
                            setState(() {
                              _selectedGuardianId = gid;
                              _nameCtrl.text = dName;
                              _errorMsg = null;
                            });
                            if (!hasPw) _submit();
                          },
                        );
                      }).toList(),
                    ),
                  ] else if (!_isSignup && widget.api.profilesHiddenForPrivacy) ...[
                    const SizedBox(height: 14),
                    const Text(
                      'Private remote access: enter your Guardian Name & PIN.',
                      style: TextStyle(color: Colors.white60, fontSize: 12),
                    ),
                  ],
                  const SizedBox(height: 18),
                  if (_isSignup) ...[
                    TextField(
                      controller: _phoneCtrl,
                      keyboardType: TextInputType.phone,
                      decoration: const InputDecoration(
                        labelText: 'Phone Number',
                        hintText: 'e.g. +91 9876543210 (changeable anytime)',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _nameCtrl,
                      decoration: const InputDecoration(
                        labelText: 'Guardian Name (e.g. Mom, Dad)',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: _emailCtrl,
                      keyboardType: TextInputType.emailAddress,
                      decoration: const InputDecoration(
                        labelText: 'Alert Email (optional)',
                        hintText: 'e.g. guardian@gmail.com (for email alerts)',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 12),
                  ] else ...[
                    TextField(
                      controller: _nameCtrl,
                      onChanged: (_) => _selectedGuardianId = null,
                      decoration: const InputDecoration(
                        labelText: 'Phone Number or Guardian Name',
                        hintText: 'Enter your phone number or name',
                        border: OutlineInputBorder(),
                      ),
                    ),
                    const SizedBox(height: 12),
                  ],
                  TextField(
                    controller: _passCtrl,
                    obscureText: true,
                    onSubmitted: (_) => _submit(),
                    decoration: InputDecoration(
                      labelText: _isSignup ? 'Password / PIN (optional)' : 'Password / PIN',
                      border: const OutlineInputBorder(),
                    ),
                  ),
                  if (_isSignup) ...[
                    const SizedBox(height: 8),
                    const Text(
                      'No OTP needed — you can change your phone number or alert email anytime in Guardian Profile.',
                      style: TextStyle(fontSize: 11.5, color: Colors.white60),
                    ),
                  ],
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
                        : Text(_isSignup ? 'Create Guardian Account' : 'Sign In'),
                  ),
                  const SizedBox(height: 14),
                  TextButton(
                    onPressed: () => setState(() {
                      _isSignup = !_isSignup;
                      _errorMsg = null;
                      _selectedGuardianId = null;
                    }),
                    child: Text(_isSignup ? 'Already have a Guardian account? Sign In' : 'New Guardian? Create Account'),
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
