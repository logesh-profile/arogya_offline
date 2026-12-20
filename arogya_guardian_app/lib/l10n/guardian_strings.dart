/// R5 Localization strings for Guardian alert readout & dashboard language switcher.
class GuardianStrings {
  final String langCode;
  const GuardianStrings(this.langCode);

  static const List<String> supportedCodes = ['en', 'te', 'ta', 'hi'];

  static GuardianStrings of(String? code) {
    final c = (code ?? 'en').toLowerCase().trim();
    return GuardianStrings(_map.containsKey(c) ? c : 'en');
  }

  String t(String key) => _map[langCode]?[key] ?? _map['en']?[key] ?? key;

  static String badgeLabel(String code) {
    switch (code) {
      case 'te':
        return 'తెలుగు';
      case 'ta':
        return 'தமிழ்';
      case 'hi':
        return 'हिन्दी';
      default:
        return 'EN';
    }
  }

  String buildAlertSpeechSummary({
    required String userName,
    required Map<String, dynamic>? screening,
    required List<Map<String, dynamic>> alerts,
  }) {
    final risk = (screening?['risk_level'] ?? 'low').toString();
    final phq9 = screening?['phq9_score'] ?? 0;
    final gad7 = screening?['gad7_score'] ?? 0;
    final topAlert = alerts.isNotEmpty ? alerts.first : null;
    final alertReason = topAlert != null ? (topAlert['reason'] ?? topAlert['title'] ?? '').toString() : '';

    switch (langCode) {
      case 'te':
        return '$userName ఆరోగ్య నివేదిక. రిస్క్ స్థాయి: $risk. PHQ-9 స్కోరు $phq9, GAD-7 స్కోరు $gad7. '
            '${alertReason.isNotEmpty ? 'తాజా హెచ్చరిక: $alertReason.' : 'ప్రస్తుతం అత్యవసర హెచ్చరికలు లేవు.'}';
      case 'ta':
        return '$userName நலன் அறிக்கை. அபாய நிலை: $risk. PHQ-9 மதிப்பெண் $phq9, GAD-7 மதிப்பெண் $gad7. '
            '${alertReason.isNotEmpty ? 'சமீபத்திய எச்சரிக்கை: $alertReason.' : 'தற்போது அவசர எச்சரிக்கைகள் இல்லை.'}';
      case 'hi':
        return '$userName की स्वास्थ्य रिपोर्ट। जोखिम स्तर: $risk। PHQ-9 स्कोर $phq9, GAD-7 स्कोर $gad7। '
            '${alertReason.isNotEmpty ? 'ताज़ा चेतावनी: $alertReason।' : 'अभी कोई आपातकालीन चेतावनी नहीं है।'}';
      default:
        return 'Wellness summary for $userName. Screening risk level is $risk. PHQ-9 is $phq9 out of 27, GAD-7 is $gad7 out of 21. '
            '${alertReason.isNotEmpty ? 'Latest alert: $alertReason.' : 'No active distress alerts right now.'}';
    }
  }

  String autoDialCountdownText(int seconds, String number) {
    switch (langCode) {
      case 'te':
        return '$seconds సెకన్లలో హెల్ప్‌లైన్ ($number) డయలర్ ఆటోమేటిక్‌గా తెరుచుకుంటుంది...';
      case 'ta':
        return '$seconds வினாடிகளில் உதவி எண் ($number) டயலர் தானாகத் திறக்கும்...';
      case 'hi':
        return '$seconds सेकंड में हेल्पलाइन ($number) डायलर अपने आप खुलेगा...';
      default:
        return 'Opening phone dialer for Tele-MANAS ($number) in ${seconds}s...';
    }
  }

  static const Map<String, Map<String, String>> _map = {
    'en': {
      'speak_summary': 'Speak Alert Aloud',
      'stop_speaking': 'Stop Reading',
      'alerts_title': 'Alerts & Why They Triggered',
      'no_alerts': 'No distress or safety alerts right now.',
      'screening_title': 'Distress Screening (PHQ-9 & GAD-7)',
      'safety_title': 'High Risk — Immediate Safety Support',
      'calm_safety_msg': 'Please stay calm and take a slow breath. You do not have to handle this alone. Free, confidential 24/7 support is available right now at Tele-MANAS (14416) and local helplines.',
      'local_helplines': 'Tele-MANAS & Local Helplines',
      'call_now': 'Call',
      'cancel_auto_dial': 'Cancel Auto-Dial',
      'helpline_settings': 'Helpline Trigger Settings',
    },
    'te': {
      'speak_summary': 'నివేదిక వినిపించు',
      'stop_speaking': 'ఆపండి',
      'alerts_title': 'హెచ్చరికలు & కారణాలు',
      'no_alerts': 'ప్రస్తుతం హెచ్చరికలు లేవు.',
      'screening_title': 'ఒత్తిడి పరీక్ష (PHQ-9 & GAD-7)',
      'safety_title': 'అధిక ప్రమాదం — తక్షణ సహాయం',
      'calm_safety_msg': 'దయచేసి ప్రశాంతంగా ఉండండి. మీరు ఒంటరిగా లేరు. Tele-MANAS (14416) మరియు స్థానిక హెల్ప్‌లైన్లలో 24/7 ఉచిత సహాయం అందుబాటులో ఉంది.',
      'local_helplines': 'Tele-MANAS & స్థానిక హెల్ప్‌లైన్లు',
      'call_now': 'కాల్',
      'cancel_auto_dial': 'ఆటో-డయల్ ఆపండి',
      'helpline_settings': 'హెల్ప్‌లైన్ ట్రిగ్గర్ సెట్టింగ్‌లు',
    },
    'ta': {
      'speak_summary': 'சுருக்கத்தைக் கேள்',
      'stop_speaking': 'நிறுத்து',
      'alerts_title': 'எச்சரிக்கைகள் & காரணங்கள்',
      'no_alerts': 'தற்போது எச்சரிக்கைகள் இல்லை.',
      'screening_title': 'மனநல மதிப்பீடு (PHQ-9 & GAD-7)',
      'safety_title': 'அதிக அபாயம் — உடனடி பாதுகாப்பு உதவி',
      'calm_safety_msg': 'தயவுசெய்து அமைதியாக இருங்கள். நீங்கள் தனியாக இல்லை. Tele-MANAS (14416) மற்றும் உள்ளூர் உதவி எண்களில் 24/7 இலவச உதவி கிடைக்கும்.',
      'local_helplines': 'Tele-MANAS & உள்ளூர் உதவி எண்கள்',
      'call_now': 'அழை',
      'cancel_auto_dial': 'ஆட்டோ-டயல் ரத்து',
      'helpline_settings': 'உதவி எண் வரம்பு அமைப்புகள்',
    },
    'hi': {
      'speak_summary': 'रिपोर्ट सुनें',
      'stop_speaking': 'रोकें',
      'alerts_title': 'चेतावनियाँ और कारण',
      'no_alerts': 'अभी कोई चेतावनी नहीं है।',
      'screening_title': 'तनाव जाँच (PHQ-9 & GAD-7)',
      'safety_title': 'उच्च जोखिम — तुरंत सुरक्षा सहायता',
      'calm_safety_msg': 'कृपया शांत रहें और गहरी सांस लें। आप अकेले नहीं हैं। Tele-MANAS (14416) और स्थानीय हेल्पलाइन पर 24/7 निःशुल्क सहायता उपलब्ध है।',
      'local_helplines': 'Tele-MANAS और स्थानीय हेल्पलाइन',
      'call_now': 'कॉल करें',
      'cancel_auto_dial': 'ऑटो-डायल रोकें',
      'helpline_settings': 'हेल्पलाइन ट्रिगर सेटिंग्स',
    },
  };
}
