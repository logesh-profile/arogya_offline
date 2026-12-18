import 'package:flutter/material.dart';
import 'screens/chat_screen.dart';
import 'screens/login_screen.dart';
import 'services/api_client.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const ArogyaUserApp());
}

class ArogyaUserApp extends StatefulWidget {
  const ArogyaUserApp({super.key});

  @override
  State<ArogyaUserApp> createState() => _ArogyaUserAppState();
}

class _ArogyaUserAppState extends State<ArogyaUserApp> {
  final UserApiClient _api = UserApiClient();
  bool _loading = true;
  bool _authenticated = false;

  @override
  void initState() {
    super.initState();
    _bootstrap();
  }

  Future<void> _bootstrap() async {
    await _api.init();
    final ok = await _api.restoreSession();
    if (!mounted) return;
    setState(() {
      _authenticated = ok;
      _loading = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Arogya Companion',
      debugShowCheckedModeBanner: false,
      theme: ThemeData.dark(useMaterial3: true).copyWith(
        scaffoldBackgroundColor: const Color(0xFF0A0A0C),
        colorScheme: ColorScheme.fromSeed(
          seedColor: Colors.tealAccent,
          brightness: Brightness.dark,
        ),
      ),
      home: _loading
          ? const Scaffold(body: Center(child: CircularProgressIndicator()))
          : _authenticated
              ? ChatScreen(
                  api: _api,
                  onSignedOut: () => setState(() => _authenticated = false),
                )
              : LoginScreen(
                  api: _api,
                  onAuthenticated: () => setState(() => _authenticated = true),
                ),
    );
  }
}
