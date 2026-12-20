/// Self-hosted R5 localization catalog for Arogya User Companion (en, te, ta, hi).
class AppStrings {
  final String langCode;
  const AppStrings(this.langCode);

  static const List<String> supportedCodes = ['auto', 'en', 'te', 'ta', 'hi'];

  static String resolveUiCode(String? pref, {String? detectedLang}) {
    final p = (pref ?? 'auto').toLowerCase().trim();
    if (p == 'auto') {
      final d = (detectedLang ?? 'en').toLowerCase().trim();
      return _catalog.containsKey(d) ? d : 'en';
    }
    return _catalog.containsKey(p) ? p : 'en';
  }

  static AppStrings of(String? pref, {String? detectedLang}) {
    return AppStrings(resolveUiCode(pref, detectedLang: detectedLang));
  }

  String t(String key) {
    return _catalog[langCode]?[key] ?? _catalog['en']?[key] ?? key;
  }

  static String languageLabel(String code) {
    switch (code) {
      case 'te':
        return 'తెలుగు (Telugu)';
      case 'ta':
        return 'தமிழ் (Tamil)';
      case 'hi':
        return 'हिन्दी (Hindi)';
      case 'en':
        return 'English';
      default:
        return 'Auto (EN / తె / త / हिं)';
    }
  }

  static String shortLanguageBadge(String code) {
    switch (code) {
      case 'te':
        return 'తెలుగు';
      case 'ta':
        return 'தமிழ்';
      case 'hi':
        return 'हिन्दी';
      case 'en':
        return 'EN';
      default:
        return 'AUTO';
    }
  }

  static const Map<String, Map<String, String>> _catalog = {
    'en': {
      'app_name': 'Arogya',
      'private_vault': 'Private local vault',
      'sign_in': 'Sign In',
      'sign_up': 'Create Account',
      'continue_google': 'Continue with Google',
      'or_local': 'OR',
      'server_url': 'Server URL',
      'name': 'Profile Name',
      'pin_optional': 'Password / PIN (optional)',
      'welcome_companion': 'Talk like you are texting a close friend',
      'welcome_sub':
          'Supports English, తెలుగు, தமிழ், and हिन्दी naturally — switch anytime.',
      'type_hint': 'Message Arogya...',
      'new_chat': 'New Chat',
      'start_voice': 'Voice Chat',
      'speaker_on': 'Voice Reply On',
      'speaker_off': 'Voice Reply Muted',
      'language': 'Language',
      'lang_desc': 'Auto, English, తెలుగు, தமிழ், हिन्दी',
      'tutorial': 'Replay Guide',
      'grounding': 'Calm Breathing',
      'checkin': 'Quick Check-In',
      'guardian_link': 'Link Guardian Code',
      'companion_settings': 'Companion Name & Vibe',
      'consent_settings': 'Consent & Helplines',
      'helplines': '24/7 Helplines (14416)',
      'logout': 'Sign Out',
      'starter_1': 'Hey, just wanted to hang out and talk',
      'starter_2': 'Heavy day today, need someone to listen',
      'starter_3': 'Let us do a quick breathing reset',
      'voice_listening': 'Listening to you...',
      'voice_thinking': 'Thinking...',
      'voice_preparing': 'Preparing voice...',
      'voice_speaking': 'Speaking... (tap orb to stop)',
      'voice_connecting': 'Connecting voice...',
      'voice_muted': 'Microphone muted',
      'crisis_title': 'You are not alone',
      'crisis_body':
          'Free confidential help is available 24/7 across India. Call Tele-MANAS at 14416 or Emergency 112.',
      'read_aloud': 'Read Aloud',
      'ok_close': 'Close',
      'skip': 'Skip',
      'back': 'Back',
      'next': 'Next',
      'start_talking': 'Start Talking',
      'onboard_1_t': '1. Friend First, Private Vault',
      'onboard_1_b':
          'Chat naturally by text or voice. Your private history stays inside your encrypted vault.',
      'onboard_2_t': '2. Speak in Your Language',
      'onboard_2_b':
          'Speak or write in Telugu, Tamil, Hindi, or English — Arogya detects it and replies in your language.',
      'onboard_3_t': '3. Trusted Family Connection',
      'onboard_3_b':
          'Only you decide when to share a one-time link code with a guardian or trusted contact.',
      'onboard_4_t': '4. Instant 14416 Helplines',
      'onboard_4_b':
          'Whenever things feel overwhelming, open Helplines to hear 24/7 support options read aloud.',
      'save': 'Save',
      'cancel': 'Cancel',
      'welcome_back': 'Welcome Back',
      'create_space': 'Create Your Space',
      'signup_subtitle': 'Private chats saved directly on your home server.',
      'login_subtitle': 'Sign in privately to continue talking right where you left off.',
      'preferred_name': 'Preferred Name',
      'profile_name': 'Profile Name',
      'pin_label': 'Password / PIN',
      'create_profile': 'Create Profile',
      'have_account': 'Already have a profile? Sign In',
      'new_account': 'New here? Create Profile',
      'server_address': 'Server address',
      'home_server_url': 'Home Laptop Server URL',
      'remote_hint': 'Private remote access: enter your Profile Name & PIN to sign in.',
      'hi_prefix': 'Hi,',
      'send_msg': 'Send message',
      'live_voice_title': 'Live Voice',
      'type_in_call': 'Type while in call...',
      'add_type_btn': '+ Type',
      'end_call': 'End Voice Call',
      'interrupt_hint': 'Tap to interrupt voice',
      'mic_perm_needed': 'Please grant microphone access',
      'voice_interrupted': 'Voice connection interrupted',
      'voice_ended': 'Voice session ended',
      'voice_start_err': 'Could not start voice session',
    },
    'te': {
      'app_name': 'ఆరోగ్య',
      'private_vault': 'ప్రైవేట్ లోకల్ వాల్ట్',
      'sign_in': 'సైన్ ఇన్',
      'sign_up': 'కొత్త ఖాతా',
      'continue_google': 'Google తో కొనసాగండి',
      'or_local': 'లేదా',
      'server_url': 'సర్వర్ URL',
      'name': 'పేరు',
      'pin_optional': 'పాస్‌వర్డ్ / PIN (ఐచ్ఛికం)',
      'welcome_companion': 'సన్నిహిత స్నేహితుడితో మాట్లాడినట్లు మాట్లాడండి',
      'welcome_sub': 'తెలుగు, English, தமிழ், हिन्दी సహజంగా పనిచేస్తాయి.',
      'type_hint': 'ఆరోగ్యకు సందేశం రాయండి...',
      'new_chat': 'కొత్త చాట్',
      'start_voice': 'వాయిస్ చాట్',
      'speaker_on': 'వాయిస్ ఆన్',
      'speaker_off': 'వాయిస్ మ్యూట్',
      'language': 'భాష (Language)',
      'lang_desc': 'ఆటో, తెలుగు, English, தமிழ், हिन्दी',
      'tutorial': 'గైడ్ మళ్లీ చూడండి',
      'grounding': 'శ్వాస వ్యాయామం',
      'checkin': 'మూడ్ చెక్-ఇన్',
      'guardian_link': 'గార్డియన్ కోడ్',
      'companion_settings': 'నేస్తం పేరు & శైలి',
      'consent_settings': 'అనుమతి & సహాయం',
      'helplines': '24/7 హెల్ప్‌లైన్ (14416)',
      'logout': 'సైన్ అవుట్',
      'starter_1': 'హాయ్, కాసేపు సరదాగా మాట్లాడుకుందామా',
      'starter_2': 'ఈరోజు చాలా బరువుగా ఉంది, కాస్త చెప్పుకోవాలని ఉంది',
      'starter_3': 'కాసేపు ప్రశాంతమైన శ్వాస వ్యాయామం చేద్దామా?',
      'voice_listening': 'వింటున్నాను...',
      'voice_thinking': 'ఆలోచిస్తున్నాను...',
      'voice_preparing': 'వాయిస్ సిద్ధమవుతోంది...',
      'voice_speaking': 'మాట్లాడుతున్నాను... (ఆపడానికి నొక్కండి)',
      'voice_connecting': 'వాయిస్ కనెక్ట్ అవుతోంది...',
      'voice_muted': 'మైక్ మ్యూట్‌లో ఉంది',
      'crisis_title': 'మీరు ఒంటరిగా లేరు',
      'crisis_body':
          'భారతదేశం అంతటా 24/7 ఉచిత సహాయం ఉంది. Tele-MANAS 14416 లేదా అత్యవసరమైతే 112 కు కాల్ చేయండి.',
      'read_aloud': 'వినిపించు',
      'ok_close': 'మూసివేయి',
      'skip': 'దాటవేయి',
      'back': 'వెనుకకు',
      'next': 'తరువాత',
      'start_talking': 'ప్రారంభించు',
      'onboard_1_t': '1. మీ ప్రైవేట్ నేస్తం',
      'onboard_1_b':
          'వాయిస్ లేదా టెక్స్ట్ ద్వారా సహజంగా మాట్లాడండి. మీ వివరాలు మీ ప్రైవేట్ ఖాతాలో భద్రంగా ఉంటాయి.',
      'onboard_2_t': '2. మీ భాషలో మాట్లాడండి',
      'onboard_2_b':
          'తెలుగు, தமிழ், हिन्दी లేదా English లో మాట్లాడితే ఆరోగ్య అదే భాషలో బదులిస్తుంది.',
      'onboard_3_t': '3. కుటుంబ అనుసంధానం',
      'onboard_3_b':
          'మీ అనుమతితో మాత్రమే వన్-టైమ్ కోడ్ ద్వారా గార్డియన్‌ను కనెక్ట్ చేయవచ్చు.',
      'onboard_4_t': '4. 14416 తక్షణ హెల్ప్‌లైన్',
      'onboard_4_b':
          'అవసరమైనప్పుడు Tele-MANAS (14416) హెల్ప్‌లైన్ వివరాలు చదవబడతాయి.',
      'save': 'సేవ్',
      'cancel': 'రద్దు',
      'welcome_back': 'మళ్ళీ స్వాగతం',
      'create_space': 'మీ ఖాతా తెరవండి',
      'signup_subtitle': 'మీ ప్రైవేట్ చాట్లు మీ హోమ్ సర్వర్‌లో భద్రంగా ఉంటాయి.',
      'login_subtitle': 'మీరు ఆపిన చోట నుండి కొనసాగించడానికి సైన్ ఇన్ చేయండి.',
      'preferred_name': 'మీ పేరు',
      'profile_name': 'ప్రొఫైల్ పేరు',
      'pin_label': 'పాస్‌వర్డ్ / PIN',
      'create_profile': 'ఖాతా సృష్టించు',
      'have_account': 'ఖాతా ఉందా? సైన్ ఇన్',
      'new_account': 'కొత్తవారా? ప్రొఫైల్ సృష్టించండి',
      'server_address': 'సర్వర్ చిరునామా',
      'home_server_url': 'హోమ్ ల్యాప్‌టాప్ సర్వర్ URL',
      'remote_hint': 'రిమోట్ యాక్సెస్: మీ ప్రొఫైల్ పేరు & PIN తో సైన్ ఇన్ చేయండి.',
      'hi_prefix': 'హాయ్,',
      'send_msg': 'పంపండి',
      'live_voice_title': 'లైవ్ వాయిస్',
      'type_in_call': 'మాట్లాడుతూ టైప్ చేయండి...',
      'add_type_btn': '+ టైప్',
      'end_call': 'కాల్ ముగించు',
      'interrupt_hint': 'ఆపడానికి నొక్కండి',
      'mic_perm_needed': 'దయచేసి మైక్రోఫోన్ అనుమతి ఇవ్వండి',
      'voice_interrupted': 'వాయిస్ కనెక్షన్ ఆగింది',
      'voice_ended': 'వాయిస్ సెషన్ ముగిసింది',
      'voice_start_err': 'వాయిస్ ప్రారంభించలేకపోయాము',
    },
    'ta': {
      'app_name': 'ஆரோக்யா',
      'private_vault': 'தனிப்பட்ட சேமிப்பகம்',
      'sign_in': 'உள்நுழை',
      'sign_up': 'புதிய கணக்கு',
      'continue_google': 'Google மூலம் தொடரவும்',
      'or_local': 'அல்லது',
      'server_url': 'சர்வர் URL',
      'name': 'பெயர்',
      'pin_optional': 'கடவுச்சொல் / PIN (விருப்பம்)',
      'welcome_companion': 'நெருங்கிய நண்பனிடம் பேசுவது போல பேசுங்கள்',
      'welcome_sub': 'தமிழ், తెలుగు, हिन्दी, English அனைத்தும் இயல்பாக வேலை செய்யும்.',
      'type_hint': 'ஆரோக்யாவிடம் சொல்லுங்கள்...',
      'new_chat': 'புதிய உரையாடல்',
      'start_voice': 'குரல் உரையாடல்',
      'speaker_on': 'குரல் ஆன்',
      'speaker_off': 'குரல் மியூட்',
      'language': 'மொழி (Language)',
      'lang_desc': 'Auto, தமிழ், English, తెలుగు, हिन्दी',
      'tutorial': 'வழிகாட்டியை மீண்டும் பார்',
      'grounding': 'மூச்சுப் பயிற்சி',
      'checkin': 'மனநிலை பதிவு',
      'guardian_link': 'கார்டியன் குறியீடு',
      'companion_settings': 'தோழன் பெயர் & பாணி',
      'consent_settings': 'அனுமதி & உதவி',
      'helplines': '24/7 உதவி எண் (14416)',
      'logout': 'வெளியேறு',
      'starter_1': 'ஹாய், சும்மா கொஞ்ச நேரம் பேசலாமா',
      'starter_2': 'இன்னைக்கு மனசு ரொம்ப பாரமா இருக்கு',
      'starter_3': 'கொஞ்சம் அமைதியா மூச்சுப் பயிற்சி செய்யலாமா?',
      'voice_listening': 'கவனிக்கிறேன்...',
      'voice_thinking': 'யோசிக்கிறேன்...',
      'voice_preparing': 'குரல் தயாராகிறது...',
      'voice_speaking': 'பேசுகிறேன்... (நிறுத்த தட்டவும்)',
      'voice_connecting': 'குரல் இணைகிறது...',
      'voice_muted': 'மைக் மியூட்',
      'crisis_title': 'நீங்கள் தனியாக இல்லை',
      'crisis_body':
          'இந்தியா முழுவதும் 24/7 இலவச உதவி உள்ளது. Tele-MANAS 14416 அல்லது 112 அழைக்கவும்.',
      'read_aloud': 'உரக்கக் கேள்',
      'ok_close': 'மூடு',
      'skip': 'தவிர்',
      'back': 'பின்',
      'next': 'அடுத்து',
      'start_talking': 'தொடங்கு',
      'onboard_1_t': '1. உங்கள் தனிப்பட்ட தோழன்',
      'onboard_1_b':
          'குரல் அல்லது உரையில் இயல்பாகப் பேசுங்கள். உங்கள் உரையாடல்கள் பாதுகாப்பாக சேமிக்கப்படும்.',
      'onboard_2_t': '2. உங்கள் மொழியில் பேசுங்கள்',
      'onboard_2_b':
          'தமிழ், తెలుగు, हिन्दी அல்லது English-ல் பேசினால் ஆரோக்யா உடனே உங்கள் மொழியில் பதில் சொல்லும்.',
      'onboard_3_t': '3. குடும்ப பாதுகாப்பு இணைப்பு',
      'onboard_3_b':
          'நீங்கள் விரும்பும்போது மட்டும் ஒருமுறை குறியீடு மூலம் குடும்பத்தினரை இணைக்கலாம்.',
      'onboard_4_t': '4. 14416 உடனடி உதவி',
      'onboard_4_b':
          'எப்போது தேவைப்பட்டாலும் Tele-MANAS (14416) உதவி விவரங்களை உரக்கக் கேட்கலாம்.',
      'save': 'சேமி',
      'cancel': 'ரத்து',
      'welcome_back': 'மீண்டும் வருக',
      'create_space': 'உங்கள் கணக்கைத் தொடங்குங்கள்',
      'signup_subtitle': 'உங்கள் தனிப்பட்ட உரையாடல்கள் உங்கள் சர்வரில் பாதுகாப்பாக இருக்கும்.',
      'login_subtitle': 'விட்ட இடத்திலிருந்து தொடர உள்நுழையவும்.',
      'preferred_name': 'உங்கள் பெயர்',
      'profile_name': 'சுயவிவரப் பெயர்',
      'pin_label': 'கடவுச்சொல் / PIN',
      'create_profile': 'கணக்கு உருவாக்கு',
      'have_account': 'ஏற்கனவே கணக்கு உள்ளதா? உள்நுழைக',
      'new_account': 'புதியவரா? கணக்கு உருவாக்கவும்',
      'server_address': 'சர்வர் முகவரி',
      'home_server_url': 'ஹோம் லேப்டாப் சர்வர் URL',
      'remote_hint': 'உங்கள் பெயர் & PIN மூலம் உள்நுழையவும்.',
      'hi_prefix': 'வணக்கம்,',
      'send_msg': 'அனுப்பு',
      'live_voice_title': 'நேரடி குரல்',
      'type_in_call': 'அழைப்பில் தட்டச்சு செய்யவும்...',
      'add_type_btn': '+ தட்டச்சு',
      'end_call': 'அழைப்பை முடி',
      'interrupt_hint': 'குரலை நிறுத்த தட்டவும்',
      'mic_perm_needed': 'மைக்ரோஃபோன் அனுமதி வழங்கவும்',
      'voice_interrupted': 'குரல் இணைப்பு துண்டிக்கப்பட்டது',
      'voice_ended': 'குரல் அமர்வு முடிந்தது',
      'voice_start_err': 'குரலைத் தொடங்க முடியவில்லை',
    },
    'hi': {
      'app_name': 'आरोग्य',
      'private_vault': 'निजी लोकल वॉल्ट',
      'sign_in': 'साइन इन',
      'sign_up': 'नया अकाउंट',
      'continue_google': 'Google से जारी रखें',
      'or_local': 'या',
      'server_url': 'सर्वर URL',
      'name': 'नाम',
      'pin_optional': 'पासवर्ड / PIN (वैकल्पिक)',
      'welcome_companion': 'करीबी दोस्त की तरह खुलकर बात करें',
      'welcome_sub': 'हिन्दी, తెలుగు, தமிழ் और English अपने आप काम करती हैं।',
      'type_hint': 'आरोग्य को संदेश लिखें...',
      'new_chat': 'नई बातचीत',
      'start_voice': 'वॉइस चैट',
      'speaker_on': 'आवाज़ चालू',
      'speaker_off': 'आवाज़ बंद',
      'language': 'भाषा (Language)',
      'lang_desc': 'ऑटो, हिन्दी, English, తెలుగు, தமிழ்',
      'tutorial': 'गाइड फिर देखें',
      'grounding': 'शांत श्वास अभ्यास',
      'checkin': 'मूड चेक-इन',
      'guardian_link': 'गार्जियन कोड',
      'companion_settings': 'साथी का नाम व अंदाज़',
      'consent_settings': 'सहमति व मदद',
      'helplines': '24/7 हेल्पलाइन (14416)',
      'logout': 'साइन आउट',
      'starter_1': 'हाय, बस थोड़ी देर बात करने का मन था',
      'starter_2': 'आज दिन भारी रहा, मन हल्का करना है',
      'starter_3': 'थोड़ी देर शांत सांस लेने का अभ्यास करें?',
      'voice_listening': 'सुन रहा हूँ...',
      'voice_thinking': 'सोच रहा हूँ...',
      'voice_preparing': 'आवाज़ तैयार हो रही है...',
      'voice_speaking': 'बोल रहा हूँ... (रोकने के लिए दबाएं)',
      'voice_connecting': 'वॉइस जुड़ रहा है...',
      'voice_muted': 'माइक बंद है',
      'crisis_title': 'आप अकेले नहीं हैं',
      'crisis_body':
          'पूरे भारत में 24/7 मुफ़्त मदद उपलब्ध है। Tele-MANAS 14416 या आपात स्थिति में 112 पर कॉल करें।',
      'read_aloud': 'सुनें',
      'ok_close': 'बंद करें',
      'skip': 'छोड़ें',
      'back': 'पीछे',
      'next': 'आगे',
      'start_talking': 'शुरू करें',
      'onboard_1_t': '1. आपका निजी दोस्त',
      'onboard_1_b':
          'आवाज़ या टेक्स्ट में आराम से बात करें। आपकी निजी बातें आपके वॉल्ट में सुरक्षित रहती हैं।',
      'onboard_2_t': '2. अपनी भाषा में बात करें',
      'onboard_2_b':
          'हिन्दी, తెలుగు, தமிழ் या English में बोलें — आरोग्य अपने आप आपकी भाषा समझकर जवाब देता है।',
      'onboard_3_t': '3. परिवार से सुरक्षित जुड़ाव',
      'onboard_3_b':
          'केवल आपकी अनुमति से ही वन-टाइम कोड द्वारा भरोसेमंद परिजन जुड़ सकते हैं।',
      'onboard_4_t': '4. 14416 तुरंत हेल्पलाइन',
      'onboard_4_b':
          'मुश्किल वक्त में हेल्पलाइन खोलकर Tele-MANAS (14416) निर्देश आवाज़ में सुनें।',
      'save': 'सेव',
      'cancel': 'रद्द करें',
      'welcome_back': 'वापसी पर स्वागत है',
      'create_space': 'अपना अकाउंट बनाएं',
      'signup_subtitle': 'आपकी निजी बातचीत आपके होम सर्वर पर सुरक्षित रहती है।',
      'login_subtitle': 'जहाँ छोड़ा था वहाँ से बात जारी रखने के लिए साइन इन करें।',
      'preferred_name': 'आपका नाम',
      'profile_name': 'प्रोफ़ाइल नाम',
      'pin_label': 'पासवर्ड / PIN',
      'create_profile': 'प्रोफ़ाइल बनाएं',
      'have_account': 'पहले से अकाउंट है? साइन इन करें',
      'new_account': 'नए हैं? प्रोफ़ाइल बनाएं',
      'server_address': 'सर्वर पता',
      'home_server_url': 'होम लैपटॉप सर्वर URL',
      'remote_hint': 'रिमोट एक्सेस: अपने प्रोफ़ाइल नाम और PIN से साइन इन करें।',
      'hi_prefix': 'नमस्ते,',
      'send_msg': 'संदेश भेजें',
      'live_voice_title': 'लाइव वॉइस',
      'type_in_call': 'कॉल के दौरान टाइप करें...',
      'add_type_btn': '+ टाइप',
      'end_call': 'वॉइस कॉल समाप्त करें',
      'interrupt_hint': 'आवाज़ रोकने के लिए टैप करें',
      'mic_perm_needed': 'कृपया माइक्रोफ़ोन की अनुमति दें',
      'voice_interrupted': 'वॉइस कनेक्शन रुक गया',
      'voice_ended': 'वॉइस कॉल समाप्त हुई',
      'voice_start_err': 'वॉइस शुरू नहीं हो सकी',
    },
  };
}
