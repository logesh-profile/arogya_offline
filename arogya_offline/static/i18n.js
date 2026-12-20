/* Arogya Offline — Self-Hosted R5 Multilingual Dictionary & Accessibility Speech Helper
 * Supports: English (en), Telugu (te), Tamil (ta), Hindi (hi) + Auto-Detect (auto)
 * Strictly 100% offline with zero external CDN URLs.
 */
(function (global) {
    "use strict";

    const SUPPORTED_LANGS = ["auto", "en", "te", "ta", "hi"];

    const TTS_LOCALES = {
        en: "en-IN",
        te: "te-IN",
        ta: "ta-IN",
        hi: "hi-IN",
    };

    const STRINGS = {
        en: {
            app_name: "Arogya",
            private_companion: "Private Companion",
            welcome_back_prefix: "Welcome back,",
            welcome_to_prefix: "Welcome to",
            welcome_desc: "Talk or type naturally — just like texting a close friend. Supports English, తెలుగు, தமிழ், and हिन्दी.",
            quick_starter_1: "Hey, just wanted to hang out and talk",
            quick_starter_2: "I had a heavy day and need to vent",
            quick_starter_3: "Can we do a quick calm breathing reset?",
            starter_prompt_tip: "Tap the waveform button below for live voice-to-voice conversation.",
            new_chat: "New Chat",
            sign_in: "Sign In",
            sign_out: "Sign Out",
            guest_space: "Guest Space",
            sign_in_hint: "Sign in to save separately",
            private_on_device: "Private on this device",
            menu_btn: "☰ Menu",
            menu_language: "Language",
            menu_language_desc: "Auto, English, తెలుగు, தமிழ், हिन्दी",
            menu_tutorial: "Replay Onboarding Guide",
            menu_tutorial_desc: "Quick 4-step walkthrough",
            menu_voice: "Change Voice",
            menu_name: "Customize AI Name",
            menu_consent: "Consent & Escalation",
            menu_consent_desc: "Trusted contact & recording settings",
            menu_checkin: "Quick Mood Check-In",
            menu_checkin_desc: "2-tap mood & stress log",
            menu_grounding: "Guided Grounding Breath",
            menu_grounding_desc: "Box 4-4-4-4 & 4-7-8 reset",
            menu_insights: "Insights & Signals",
            menu_insights_desc: "View wellness cues",
            menu_crisis: "Safety & Helplines (14416)",
            menu_crisis_desc: "Tele-MANAS & urgent support",
            menu_theme: "Switch Light / Dark",
            type_placeholder: "Message Arogya...",
            voice_listening: "Listening to you...",
            voice_thinking: "Thinking...",
            voice_preparing: "Preparing voice...",
            voice_speaking: "Speaking... (tap orb to stop)",
            voice_connecting: "Connecting offline voice...",
            voice_starting_mic: "Starting microphone...",
            voice_allow_mic: "Please allow microphone access",
            voice_interrupted: "Connection interrupted — tap ✕ to close",
            voice_ended: "Voice session ended — tap ✕ to close",
            voice_type_instead: "Type a message inside voice chat...",
            crisis_title: "You don't have to carry this alone",
            crisis_body: "Free, confidential 24/7 support is one call away across India. Call Tele-MANAS at 14416 (toll-free, Hindi/English/Tamil/Telugu & regional languages) or 112 in emergencies.",
            crisis_speak_btn: "🔊 Read Helplines Aloud",
            crisis_close: "I'm okay for now",
            checkin_title: "Quick Check-In",
            checkin_save: "Save Check-In",
            lang_modal_title: "Language Preference",
            lang_modal_desc: "Choose Auto-Switch so Arogya replies in your spoken/typed language, or lock a language.",
            lang_auto: "Auto-Switch (English + తెలుగు + தமிழ் + हिन्दी)",
            lang_en: "English (Indian English Neural Voice)",
            lang_te: "తెలుగు (Telugu)",
            lang_ta: "தமிழ் (Tamil)",
            lang_hi: "हिन्दी (Hindi)",
            onboard_title: "Welcome to Arogya",
            onboard_skip: "Skip",
            onboard_back: "Back",
            onboard_next: "Next",
            onboard_done: "Start Talking",
            onboard_step_1_title: "1. Private Friend, Zero Judgment",
            onboard_step_1_body: "Chat by voice or text like talking to a close friend. Your conversations stay in your private vault on this device.",
            onboard_step_2_title: "2. Speak Naturally in Your Language",
            onboard_step_2_body: "Switch anytime between English, తెలుగు, தமிழ், and हिन्दी — Arogya automatically detects your language and speaks back.",
            onboard_step_3_title: "3. Quiet Support for Your Loved Ones",
            onboard_step_3_body: "Only you can link a trusted family member or guardian with a one-time code, so someone who cares knows if you're struggling.",
            onboard_step_4_title: "4. Instant 24/7 Helplines",
            onboard_step_4_body: "In tough moments, open Safety & Helplines in the menu or say you need help to reach Tele-MANAS (14416) right away and hear steps aloud.",
            back_to_chat: "← Back to Chat",
            login_title: "Welcome Back",
            login_sub: "Sign in privately on your local machine — zero internet required.",
            login_name_label: "Profile Name",
            login_pass_label: "Password / PIN (optional if quick profile)",
            login_btn: "Sign In Locally",
            signup_title: "Create Your Space",
            signup_btn: "Create Offline Account",
        },
        te: {
            app_name: "ఆరోగ్య",
            private_companion: "ప్రైవేట్ నేస్తం",
            welcome_back_prefix: "తిరిగి స్వాగతం,",
            welcome_to_prefix: "స్వాగతం —",
            welcome_desc: "సన్నిహిత స్నేహితుడితో మాట్లాడినట్లు సహజంగా మాట్లాడండి లేదా టైప్ చేయండి. తెలుగు, English, தமிழ், हिन्दी అందుబాటులో ఉన్నాయి.",
            quick_starter_1: "హాయ్, కాసేపు సరదాగా మాట్లాడుకుందామా",
            quick_starter_2: "ఈరోజు చాలా బరువుగా ఉంది, కాస్త చెప్పుకోవాలని ఉంది",
            quick_starter_3: "మనం కాసేపు ప్రశాంతమైన శ్వాస వ్యాయామం చేద్దామా?",
            starter_prompt_tip: "వాయిస్-టు-వాయిస్ సంభాషణ కోసం క్రింద ఉన్న మైక్/వేవ్ బటన్ నొక్కండి.",
            new_chat: "కొత్త చాట్",
            sign_in: "సైన్ ఇన్",
            sign_out: "సైన్ అవుట్",
            guest_space: "అతిథి స్థలం",
            sign_in_hint: "విడిగా సేవ్ చేయడానికి సైన్ ఇన్ చేయండి",
            private_on_device: "ఈ పరికరంలో పూర్తిగా ప్రైవేట్",
            menu_btn: "☰ మెనూ",
            menu_language: "భాష (Language)",
            menu_language_desc: "ఆటో, English, తెలుగు, தமிழ், हिन्दी",
            menu_tutorial: "గైడ్ మళ్లీ చూడండి",
            menu_tutorial_desc: "4 సులభమైన దశల పరిచయం",
            menu_voice: "వాయిస్ మార్చండి",
            menu_name: "నేస్తం పేరు మార్చండి",
            menu_consent: "అనుమతి & అత్యవసర సమాచారం",
            menu_consent_desc: "నమ్మకమైన వ్యక్తి & రికార్డింగ్ సెట్టింగ్స్",
            menu_checkin: "త్వరిత మూడ్ చెక్-ఇన్",
            menu_checkin_desc: "2 క్లిక్‌లలో మీ భావన నమోదు చేయండి",
            menu_grounding: "ప్రశాంత శ్వాస వ్యాయామం",
            menu_grounding_desc: "బాక్స్ 4-4-4-4 & 4-7-8 శ్వాస",
            menu_insights: "సూచనలు & నివేదిక",
            menu_insights_desc: "మనస్సు స్థితి గమనికలు",
            menu_crisis: "సహాయం & హెల్ప్‌లైన్ (14416)",
            menu_crisis_desc: "Tele-MANAS 24/7 ఉచిత సహాయం",
            menu_theme: "లైట్ / డార్క్ థీమ్ మార్చండి",
            type_placeholder: "ఆరోగ్యకు సందేశం రాయండి...",
            voice_listening: "వింటున్నాను...",
            voice_thinking: "ఆలోచిస్తున్నాను...",
            voice_preparing: "మాట సిద్ధం చేస్తున్నాను...",
            voice_speaking: "మాట్లాడుతున్నాను... (ఆపడానికి బటన్ నొక్కండి)",
            voice_connecting: "ఆఫ్‌లైన్ వాయిస్ కనెక్ట్ అవుతోంది...",
            voice_starting_mic: "మైక్రోఫోన్ మొదలవుతోంది...",
            voice_allow_mic: "దయచేసి మైక్రోఫోన్ అనుమతి ఇవ్వండి",
            voice_interrupted: "కనెక్షన్ ఆగింది — మూసివేయడానికి ✕ నొక్కండి",
            voice_ended: "వాయిస్ సెషన్ ముగిసింది — మూసివేయడానికి ✕ నొక్కండి",
            voice_type_instead: "వాయిస్ చాట్‌లో టైప్ చేయండి...",
            crisis_title: "మీరు ఒంటరిగా లేరు — సహాయం అందుబాటులో ఉంది",
            crisis_body: "భారతదేశం అంతటా 24/7 ఉచిత మరియు రహస్య సహాయం అందుబాటులో ఉంది. Tele-MANAS నంబర్ 14416 (తెలుగు, ఇంగ్లీష్, హిందీ, తమిళం) లేదా అత్యవసరమైతే 112 కు కాల్ చేయండి.",
            crisis_speak_btn: "🔊 హెల్ప్‌లైన్ వివరాలు వినిపించు",
            crisis_close: "ఇప్పుడు పర్వాలేదు",
            checkin_title: "త్వరిత మూడ్ చెక్-ఇన్",
            checkin_save: "సేవ్ చేయండి",
            lang_modal_title: "భాష ఎంపిక",
            lang_modal_desc: "మీరు మాట్లాడే భాషలోనే సమాధానం రావడానికి Auto-Switch ఎంచుకోండి, లేదా ఒక భాషను ఎంచుకోండి.",
            lang_auto: "Auto-Switch (English + తెలుగు + தமிழ் + हिन्दी)",
            lang_en: "English (ఇంగ్లీష్)",
            lang_te: "తెలుగు (Telugu)",
            lang_ta: "தமிழ் (Tamil)",
            lang_hi: "हिन्दी (Hindi)",
            onboard_title: "ఆరోగ్యకు స్వాగతం",
            onboard_skip: "దాటవేయి",
            onboard_back: "వెనుకకు",
            onboard_next: "తరువాత",
            onboard_done: "మాట్లాడటం ప్రారంభించండి",
            onboard_step_1_title: "1. మీ ప్రైవేట్ నేస్తం",
            onboard_step_1_body: "సన్నిహిత మిత్రుడితో మాట్లాడినట్లు వాయిస్ లేదా టెక్స్ట్ ద్వారా మాట్లాడండి. మీ మాటలు ఈ పరికరంలోనే రహస్యంగా ఉంటాయి.",
            onboard_step_2_title: "2. మీ స్వంత భాషలో మాట్లాడండి",
            onboard_step_2_body: "తెలుగు, தமிழ், हिन्दी లేదా English లో సహజంగా మాట్లాడండి — ఆరోగ్య మీ భాషలోనే తిరిగి సమాధానం ఇస్తుంది.",
            onboard_step_3_title: "3. మీ కుటుంబ సభ్యుల రక్షణ",
            onboard_step_3_body: "మీరు అనుమతిస్తే మాత్రమే నమ్మకమైన కుటుంబ సభ్యులు వన్-టైమ్ కోడ్ ద్వారా మీ ఆరోగ్య సమాచారం పొందుతారు.",
            onboard_step_4_title: "4. 24/7 అత్యవసర సహాయం",
            onboard_step_4_body: "కష్టమైన సమయంలో మెనూలోని 14416 Tele-MANAS హెల్ప్‌లైన్ తెరిచి వివరాలు వినవచ్చు.",
            back_to_chat: "← చాట్‌కు వెళ్ళండి",
            login_title: "తిరిగి స్వాగతం",
            login_sub: "మీ పరికరంలోనే ప్రైవేట్‌గా సైన్ ఇన్ అవ్వండి.",
            login_name_label: "ప్రొఫైల్ పేరు",
            login_pass_label: "పాస్‌వర్డ్ / PIN (ఐచ్ఛికం)",
            login_btn: "సైన్ ఇన్",
            signup_title: "కొత్త ప్రొఫైల్",
            signup_btn: "ప్రొఫైల్ సృష్టించండి",
        },
        ta: {
            app_name: "ஆரோக்யா",
            private_companion: "தனிப்பட்ட தோழன்",
            welcome_back_prefix: "மீண்டும் வரவேற்கிறோம்,",
            welcome_to_prefix: "வணக்கம் —",
            welcome_desc: "நெருங்கிய நண்பரிடம் பேசுவது போல இயல்பாகப் பேசுங்கள் அல்லது டைப் செய்யுங்கள். தமிழ், తెలుగు, हिन्दी மற்றும் English ஆதரவு உள்ளது.",
            quick_starter_1: "ஹாய், சும்மா கொஞ்ச நேரம் பேசலாமா",
            quick_starter_2: "இன்னைக்கு ரொம்ப மனசு பாரமா இருக்கு",
            quick_starter_3: "கொஞ்சம் அமைதியா மூச்சுப் பயிற்சி செய்யலாமா?",
            starter_prompt_tip: "நேரடி குரல் உரையாடலுக்கு கீழே உள்ள அலை பட்டனைத் தட்டவும்.",
            new_chat: "புதிய உரையாடல்",
            sign_in: "உள்நுழை",
            sign_out: "வெளியேறு",
            guest_space: "விருந்தினர் இடம்",
            sign_in_hint: "தனியாக சேமிக்க உள்நுழையவும்",
            private_on_device: "இந்த சாதனத்தில் முற்றிலும் தனிப்பட்டது",
            menu_btn: "☰ மெனு",
            menu_language: "மொழி (Language)",
            menu_language_desc: "Auto, English, தமிழ், తెలుగు, हिन्दी",
            menu_tutorial: "வழிகாட்டியை மீண்டும் பார்",
            menu_tutorial_desc: "4 எளிய படிகள் அறிமுகம்",
            menu_voice: "குரலை மாற்று",
            menu_name: "தோழன் பெயரை மாற்று",
            menu_consent: "அனுமதி & அவசர தகவல்",
            menu_consent_desc: "நம்பகமான தொடர்பு & பதிவு அமைப்பு",
            menu_checkin: "விரைவு மனநிலை பதிவு",
            menu_checkin_desc: "2 தட்டலில் மனநிலை பதிவு",
            menu_grounding: "அமைதி மூச்சுப் பயிற்சி",
            menu_grounding_desc: "பாக்ஸ் 4-4-4-4 & 4-7-8 பயிற்சி",
            menu_insights: "மனநல குறிப்புகள்",
            menu_insights_desc: "நிலைமை விவரம்",
            menu_crisis: "உதவி & ஹெல்ப்லைன் (14416)",
            menu_crisis_desc: "Tele-MANAS 24/7 இலவச உதவி",
            menu_theme: "ஒளி / இருள் தீம் மாற்று",
            type_placeholder: "ஆரோக்யாவிடம் சொல்லுங்கள்...",
            voice_listening: "கவனிக்கிறேன்...",
            voice_thinking: "யோசிக்கிறேன்...",
            voice_preparing: "பதில் தயாராகிறது...",
            voice_speaking: "பேசுகிறேன்... (நிறுத்த தட்டவும்)",
            voice_connecting: "ஆஃப்லைன் குரல் இணைகிறது...",
            voice_starting_mic: "மைக்ரோஃபோன் தொடங்குகிறது...",
            voice_allow_mic: "மைக்ரோஃபோன் அனுமதி வழங்கவும்",
            voice_interrupted: "இணைப்பு துண்டிக்கப்பட்டது — மூட ✕ தட்டவும்",
            voice_ended: "குரல் உரையாடல் முடிந்தது — மூட ✕ தட்டவும்",
            voice_type_instead: "குரல் உரையாடலில் டைப் செய்யவும்...",
            crisis_title: "நீங்கள் தனியாக இல்லை — உதவி அருகில் உள்ளது",
            crisis_body: "இந்தியா முழுவதும் 24/7 இலவச மற்றும் ரகசிய உதவி உள்ளது. Tele-MANAS எண் 14416 (தமிழ், தெலுங்கு, இந்தி, ஆங்கிலம்) அல்லது அவசரத்திற்கு 112 அழைக்கவும்.",
            crisis_speak_btn: "🔊 உதவி எண்களை உரக்கக் கேள்",
            crisis_close: "இப்போது பரவாயில்லை",
            checkin_title: "விரைவு மனநிலை பதிவு",
            checkin_save: "சேமி",
            lang_modal_title: "மொழி விருப்பம்",
            lang_modal_desc: "நீங்கள் பேசும் மொழியிலேயே பதில் வர Auto-Switch தேர்ந்தெடுக்கவும், அல்லது ஒரு மொழியை தேர்வு செய்யவும்.",
            lang_auto: "Auto-Switch (English + தமிழ் + తెలుగు + हिन्दी)",
            lang_en: "English (ஆங்கிலம்)",
            lang_te: "తెలుగు (தெலுங்கு)",
            lang_ta: "தமிழ் (Tamil)",
            lang_hi: "हिन्दी (இந்தி)",
            onboard_title: "ஆரோக்யாவுக்கு வரவேற்கிறோம்",
            onboard_skip: "தவிர்",
            onboard_back: "பின்",
            onboard_next: "அடுத்து",
            onboard_done: "பேசத் தொடங்கு",
            onboard_step_1_title: "1. தீர்ப்பு இல்லாத நண்பன்",
            onboard_step_1_body: "நெருங்கிய நண்பரிடம் பேசுவது போல குரல் அல்லது உரையில் பேசுங்கள். உங்கள் தகவல்கள் இந்த சாதனத்திலேயே பாதுகாப்பாக இருக்கும்.",
            onboard_step_2_title: "2. உங்கள் தாய்மொழியில் பேசுங்கள்",
            onboard_step_2_body: "தமிழ், తెలుగు, हिन्दी அல்லது English-ல் பேசுங்கள் — ஆரோக்யா தானாகப் புரிந்து உங்கள் மொழியிலேயே பதில் சொல்லும்.",
            onboard_step_3_title: "3. குடும்பப் பாதுகாப்பு விருப்பம்",
            onboard_step_3_body: "நீங்கள் அனுமதிக்கும்போது மட்டும் ஒருமுறை குறியீடு மூலம் குடும்பத்தினர் முக்கிய எச்சரிக்கைகளைப் பெற முடியும்.",
            onboard_step_4_title: "4. உடனடி 24/7 உதவி",
            onboard_step_4_body: "மிகக் கடினமான நேரத்தில் மெனுவில் உள்ள 14416 Tele-MANAS உதவி எண்ணை உடனே பார்க்கவும் கேட்கவும் முடியும்.",
            back_to_chat: "← உரையாடலுக்குத் திரும்பு",
            login_title: "மீண்டும் வருக",
            login_sub: "உங்கள் சாதனத்தில் தனிப்பட்ட முறையில் உள்நுழையவும்.",
            login_name_label: "பெயர்",
            login_pass_label: "கடவுச்சொல் / PIN (விருப்பம்)",
            login_btn: "உள்நுழை",
            signup_title: "புதிய கணக்கு",
            signup_btn: "கணக்கு உருவாக்கு",
        },
        hi: {
            app_name: "आरोग्य",
            private_companion: "निजी साथी",
            welcome_back_prefix: "वापसी पर स्वागत है,",
            welcome_to_prefix: "स्वागत है —",
            welcome_desc: "किसी करीबी दोस्त की तरह खुलकर बात करें या लिखें। हिन्दी, తెలుగు, தமிழ் और English सब समझता है।",
            quick_starter_1: "हाय, बस थोड़ी देर बात करने का मन था",
            quick_starter_2: "आज दिन बहुत भारी रहा, मन हल्का करना है",
            quick_starter_3: "क्या हम थोड़ी देर शांत सांस लेने का अभ्यास करें?",
            starter_prompt_tip: "लाइव वॉइस बात करने के लिए नीचे वेवफ़ॉर्म बटन दबाएं।",
            new_chat: "नई बातचीत",
            sign_in: "साइन इन",
            sign_out: "साइन आउट",
            guest_space: "अतिथि स्थान",
            sign_in_hint: "अलग से सेव करने के लिए साइन इन करें",
            private_on_device: "इस डिवाइस पर पूरी तरह निजी",
            menu_btn: "☰ मेनू",
            menu_language: "भाषा (Language)",
            menu_language_desc: "ऑटो, English, हिन्दी, తెలుగు, தமிழ்",
            menu_tutorial: "गाइड फिर से देखें",
            menu_tutorial_desc: "4 आसान कदमों में परिचय",
            menu_voice: "आवाज़ बदलें",
            menu_name: "साथी का नाम बदलें",
            menu_consent: "सहमति और मदद सेटिंग",
            menu_consent_desc: "भरोसेमंद संपर्क और रिकॉर्डिंग सेटिंग",
            menu_checkin: "त्वरित मूड चेक-इन",
            menu_checkin_desc: "2 क्लिक में मूड लिखें",
            menu_grounding: "शांत श्वास अभ्यास",
            menu_grounding_desc: "बॉक्स 4-4-4-4 और 4-7-8 श्वास",
            menu_insights: "स्थिति और संकेत",
            menu_insights_desc: "मानसिक स्थिति की झलक",
            menu_crisis: "सहायता व हेल्पलाइन (14416)",
            menu_crisis_desc: "Tele-MANAS 24/7 मुफ़्त मदद",
            menu_theme: "लाइट / डार्क थीम बदलें",
            type_placeholder: "आरोग्य को संदेश लिखें...",
            voice_listening: "सुन रहा हूँ...",
            voice_thinking: "सोच रहा हूँ...",
            voice_preparing: "आवाज़ तैयार हो रही है...",
            voice_speaking: "बोल रहा हूँ... (रोकने के लिए दबाएं)",
            voice_connecting: "ऑफ़लाइन वॉइस जुड़ रहा है...",
            voice_starting_mic: "माइक्रोफ़ोन शुरू हो रहा है...",
            voice_allow_mic: "कृपया माइक्रोफ़ोन की अनुमति दें",
            voice_interrupted: "कनेक्शन टूटा — बंद करने के लिए ✕ दबाएं",
            voice_ended: "वॉइस सत्र समाप्त — बंद करने के लिए ✕ दबाएं",
            voice_type_instead: "वॉइस चैट में लिखें...",
            crisis_title: "आप अकेले नहीं हैं — मदद उपलब्ध है",
            crisis_body: "पूरे भारत में 24/7 मुफ़्त और गोपनीय सहायता उपलब्ध है। Tele-MANAS 14416 (हिन्दी, अंग्रेज़ी, तमिल, तेलुगु) या आपात स्थिति में 112 पर कॉल करें।",
            crisis_speak_btn: "🔊 हेल्पलाइन सुनें",
            crisis_close: "अभी ठीक हूँ",
            checkin_title: "त्वरित मूड चेक-इन",
            checkin_save: "सेव करें",
            lang_modal_title: "भाषा चुनें",
            lang_modal_desc: "आप जिस भाषा में बोलें या लिखें उसी में जवाब के लिए Auto-Switch चुनें, या कोई एक भाषा चुनें।",
            lang_auto: "Auto-Switch (English + हिन्दी + తెలుగు + தமிழ்)",
            lang_en: "English (अंग्रेज़ी)",
            lang_te: "తెలుగు (तेलुगु)",
            lang_ta: "தமிழ் (तमिल)",
            lang_hi: "हिन्दी (Hindi)",
            onboard_title: "आरोग्य में स्वागत है",
            onboard_skip: "छोड़ें",
            onboard_back: "पीछे",
            onboard_next: "आगे",
            onboard_done: "बात शुरू करें",
            onboard_step_1_title: "1. आपका निजी दोस्त",
            onboard_step_1_body: "किसी करीबी दोस्त की तरह आवाज़ या टेक्स्ट से बात करें। आपकी बातें आपके डिवाइस में ही सुरक्षित रहती हैं।",
            onboard_step_2_title: "2. अपनी भाषा में बोलें",
            onboard_step_2_body: "हिन्दी, తెలుగు, தமிழ் या English में आसानी से बात करें — आरोग्य अपने आप भाषा पहचानकर उसी भाषा में बोलता है।",
            onboard_step_3_title: "3. परिवार से सुरक्षित जुड़ाव",
            onboard_step_3_body: "सिर्फ़ आपकी अनुमति से ही कोई भरोसेमंद परिजन वन-टाइम कोड से ज़रूरी अलर्ट देख सकता है।",
            onboard_step_4_title: "4. 24/7 तुरंत हेल्पलाइन",
            onboard_step_4_body: "कठिन समय में मेनू से Tele-MANAS (14416) खोलें और निर्देश आवाज़ में सुनें।",
            back_to_chat: "← चैट पर वापस जाएं",
            login_title: "वापसी पर स्वागत है",
            login_sub: "अपने डिवाइस पर निजी रूप से साइन इन करें।",
            login_name_label: "प्रोफ़ाइल नाम",
            login_pass_label: "पासवर्ड / PIN (वैकल्पिक)",
            login_btn: "साइन इन करें",
            signup_title: "नया प्रोफ़ाइल बनाएं",
            signup_btn: "अकाउंट बनाएं",
        },
    };

    function getUiLang(pref) {
        const raw = (pref || localStorage.getItem("arogya_language_pref") || "auto").toLowerCase();
        if (raw === "auto") {
            return (localStorage.getItem("arogya_detected_lang") || "en").toLowerCase();
        }
        return STRINGS[raw] ? raw : "en";
    }

    function t(key, pref) {
        const lang = getUiLang(pref);
        return (STRINGS[lang] && STRINGS[lang][key]) || STRINGS.en[key] || key;
    }

    function speakWithDeviceTts(text, langCode, onEnd) {
        if (!text || !text.trim() || !("speechSynthesis" in global)) {
            if (typeof onEnd === "function") onEnd();
            return false;
        }
        try {
            global.speechSynthesis.cancel();
            const utter = new SpeechSynthesisUtterance(text);
            const code = (langCode || "en").slice(0, 2).toLowerCase();
            const targetLocale = TTS_LOCALES[code] || "en-IN";
            utter.lang = targetLocale;
            const voices = global.speechSynthesis.getVoices ? global.speechSynthesis.getVoices() : [];
            const match = voices.find((v) => v.lang && v.lang.toLowerCase() === targetLocale.toLowerCase())
                || voices.find((v) => v.lang && v.lang.toLowerCase().startsWith(code));
            if (match) utter.voice = match;
            utter.rate = code === "en" ? 1.0 : 0.96;
            if (typeof onEnd === "function") {
                utter.onend = onEnd;
                utter.onerror = onEnd;
            }
            global.speechSynthesis.speak(utter);
            return true;
        } catch (_) {
            if (typeof onEnd === "function") onEnd();
            return false;
        }
    }

    function stopDeviceTts() {
        try {
            if ("speechSynthesis" in global) global.speechSynthesis.cancel();
        } catch (_) {}
    }

    function applyTranslations(pref) {
        const uiLang = getUiLang(pref);
        document.documentElement.lang = uiLang;
        document.querySelectorAll("[data-i18n]").forEach((el) => {
            const k = el.getAttribute("data-i18n");
            if (k) el.textContent = t(k, pref);
        });
        document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
            const k = el.getAttribute("data-i18n-placeholder");
            if (k) el.setAttribute("placeholder", t(k, pref));
        });
        document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
            const k = el.getAttribute("data-i18n-aria");
            if (k) el.setAttribute("aria-label", t(k, pref));
        });
    }

    global.ArogyaI18n = {
        SUPPORTED_LANGS,
        TTS_LOCALES,
        STRINGS,
        getUiLang,
        t,
        applyTranslations,
        speakWithDeviceTts,
        stopDeviceTts,
    };
})(window);
