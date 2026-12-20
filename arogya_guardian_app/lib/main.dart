import 'package:flutter/material.dart';
import 'screens/guardian_dashboard_screen.dart';
import 'screens/guardian_login_screen.dart';
import 'screens/pair_user_screen.dart';
import 'services/guardian_api.dart';
import 'services/guardian_background_service.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const ArogyaGuardianApp());
}

class ArogyaGuardianApp extends StatefulWidget {
  const ArogyaGuardianApp({super.key});

  @override
  State<ArogyaGuardianApp> createState() => _ArogyaGuardianAppState();
}

class _ArogyaGuardianAppState extends State<ArogyaGuardianApp> {
  final GuardianApiClient _api = GuardianApiClient();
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
    await GuardianBackgroundService.init(_api);
    if (!mounted) return;
    setState(() {
      _authenticated = ok;
      _loading = false;
    });
  }

  @override
  Widget build(BuildContext context) {
    Widget home;
    if (_loading) {
      home = const Scaffold(body: Center(child: CircularProgressIndicator()));
    } else if (!_authenticated) {
      home = GuardianLoginScreen(
        api: _api,
        onAuthenticated: () => setState(() => _authenticated = true),
      );
    } else if (_api.linkedUsers.isEmpty) {
      home = PairUserScreen(
        api: _api,
        onLinked: () => setState(() {}),
        onSignOut: () async {
          await _api.logout();
          setState(() => _authenticated = false);
        },
      );
    } else {
      home = GuardianDashboardScreen(
        api: _api,
        onSignedOut: () => setState(() => _authenticated = false),
      );
    }

    return MaterialApp(
      title: 'Arogya Guardian',
      debugShowCheckedModeBanner: false,
      theme: ThemeData.dark(useMaterial3: true).copyWith(
        scaffoldBackgroundColor: const Color(0xFF0A0A0C),
        colorScheme: ColorScheme.fromSeed(
          seedColor: Colors.amberAccent,
          brightness: Brightness.dark,
        ),
      ),
      home: home,
    );
  }
}
