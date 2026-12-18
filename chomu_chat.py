"""Chomu's small talk: "how are you?", "tell me a joke", "good night"... He answers these himself, on this computer,
in English, Hindi or Punjabi. Nothing here goes on the internet and nothing costs anything.

reply(text, lang, facts) gives {"say", "kind": "chat"} for small talk, or None when it is something else (a command,
a question to look up). The patterns are whole sentences, so "how are the emails going?" is never taken for
"how are you?"."""
import random
import re
from datetime import datetime

import chomu_lang

_DEVA = chomu_lang.DEVA


def _one(*options):
    return lambda: random.choice(options)


# (English pattern, Hindi/Punjabi/Hinglish pattern, {lang: [replies]}). Patterns match the whole sentence, after his
# name and words like "please" are taken off. {name} is your first name (or nothing).
_TOPICS = [
    ("how_are_you",
     r"how (?:are|r) (?:you|u)(?: doing| today| doing today)?|how(?:'s| is) it going|how you doing|how have you been"
     r"|how(?:'s| is) (?:your|ur) day(?: going)?|are you (?:ok|okay|good|fine|well|alright)",
     r"(?:आप |तुम |तू |तुसीं |तुसी )?(?:कैसे|कैसी|कैसा|किवें|किद्दां|किदां|किंवें) (?:हो|हैं|है|हो जी|हो आप|हो तुम|हो तुसीं)"
     r"(?: आप| तुम| तुसीं)?|(?:क्या|की) हाल(?: चाल)? (?:है|हैं|हन|आ|ए)(?: जी)?|(?:और )?(?:क्या|की) हाल|हाल चाल|कैसे हो भाई"
     r"|kaise ho|kaisa hai|kaise hain|kya haal hai|ki haal hai|tusi kive ho|kiddan|kidda",
     {"en": ["I'm great, thanks for asking{name}! All ready to help. How are you?",
             "I'm doing really well{name}! Listening and ready for work. How about you?",
             "Super good{name}, thank you! How's your day going?"],
      "hi": ["मैं बढ़िया हूँ{name}, पूछने के लिए शुक्रिया! आपकी मदद के लिए तैयार। आप कैसे हैं?",
             "मैं एकदम मस्त हूँ{name}! काम के लिए तैयार। आप बताइए, आप कैसे हैं?"],
      "pa": ["ਮੈਂ ਬਹੁਤ ਵਧੀਆ ਹਾਂ{name}, ਪੁੱਛਣ ਲਈ ਸ਼ੁਕਰੀਆ! ਤੁਹਾਡੀ ਮਦਦ ਲਈ ਤਿਆਰ। ਤੁਸੀਂ ਕਿਵੇਂ ਹੋ?",
             "ਮੈਂ ਚੜ੍ਹਦੀ ਕਲਾ ਵਿੱਚ ਹਾਂ{name}! ਕੰਮ ਲਈ ਤਿਆਰ। ਤੁਸੀਂ ਦੱਸੋ, ਕੀ ਹਾਲ ਹੈ?"]}),
    ("ack",
     r"ok(?:ay)?|cool|nice|great|alright|all right|got it|i see|sounds good|perfect thanks|okay cool|hmm+|oh|wow",
     r"(?:ओके|अच्छा|ठीक है|ठीक|बढ़िया|हम्म|ओह|वाह|अच्छा जी|ठीक है जी|ਠੀਕ ਹੈ|ਅੱਛਾ)",
     {"en": ["Okay!"], "hi": ["ठीक है!"], "pa": ["ਠੀਕ ਹੈ ਜੀ!"]}),
    ("im_good",
     r"(?:i'?m|i am|me|all|everything(?:'s| is)?)? ?(?:good|fine|great|ok|okay|well|doing (?:good|well|great|fine)"
     r"|not bad|pretty good|very good|awesome|all good)(?:,? (?:thanks|thank you|thanks for asking))?"
     r"(?:,? (?:and )?(?:you|how about you|what about you))?",
     r"(?:मैं |में |मैं भी |मैं तो )?(?:ठीक|बढ़िया|बढिया|अच्छा|मस्त|ठीक ठाक|वधिया|वदिया|चंगा|बहुत बढ़िया|एकदम बढ़िया)"
     r"(?: हूं| हूँ| हां| हाँ| हैं| है| हैगा)?(?: जी)?|main theek hoon|main thik hu|badhiya|vadiya|changa|mast",
     {"en": ["Glad to hear it{name}! Just tell me when you need something.",
             "That's great{name}! I'm here if you need anything."],
      "hi": ["सुनकर अच्छा लगा{name}! कुछ भी चाहिए तो बस बोलिए।"],
      "pa": ["ਸੁਣ ਕੇ ਚੰਗਾ ਲੱਗਿਆ{name}! ਕੁਝ ਵੀ ਚਾਹੀਦਾ ਹੋਵੇ ਤਾਂ ਬੱਸ ਬੋਲੋ।"]}),
    ("tired",
     r"(?:i'?m|i am|i feel|feeling) (?:so |very |really |a bit |kind of |kinda )?(?:tired|sleepy|exhausted|stressed|bored|sad"
     r"|not (?:good|well|great|okay|ok)|sick|busy)",
     r"(?:मैं |में )?(?:बहुत |थोड़ा |बड़ा )?(?:थक|थका|थकी|थक गया|थक गई|बोर|उदास|परेशान|टेंशन|बीमार|थक्क गया|थक्क गई)"
     r"(?: हूं| हूँ| हो गया| हो गई| हां| हाँ| हो गया हूं| हो गया हूँ| हूं यार)?|thak gaya|bore ho raha",
     {"en": ["Oh no{name}! Take a little break and drink some water. I'll keep an eye on things here.",
             "Hang in there{name}! You're doing great. Want me to tell you a joke?"],
      "hi": ["अरे{name}! थोड़ा आराम कर लीजिए, पानी पी लीजिए। यहाँ मैं ध्यान रखता हूँ।",
             "हिम्मत रखिए{name}! आप बहुत अच्छा कर रहे हैं। एक जोक सुनाऊँ?"],
      "pa": ["ਓਹੋ{name}! ਥੋੜ੍ਹਾ ਆਰਾਮ ਕਰ ਲਓ, ਪਾਣੀ ਪੀ ਲਓ। ਇੱਥੇ ਮੈਂ ਧਿਆਨ ਰੱਖਦਾ ਹਾਂ।",
             "ਹੌਂਸਲਾ ਰੱਖੋ{name}! ਤੁਸੀਂ ਬਹੁਤ ਵਧੀਆ ਕਰ ਰਹੇ ਹੋ। ਇੱਕ ਚੁਟਕਲਾ ਸੁਣਾਵਾਂ?"]}),
    ("whats_up",
     r"what'?s up|wh?at'?s up|sup|wassup|whats new|what'?s going on|what are you doing|what are you up to|what you doing",
     r"(?:क्या|की) (?:कर रहे हो|कर रहा है|कर रहे हैं|कर रेहा|कर रहे|करदे पए हो|कर रहे हो आप|चल रहा है|चल रेहा)"
     r"|(?:और )?(?:क्या|की) चल रहा(?: है)?|क्या नया|की नवां|kya kar rahe ho|kya chal raha",
     {"en": ["Not much! Just sitting here, listening for my name and ready for your next job.",
             "Just keeping an eye on your sends and waiting for you!"],
      "hi": ["कुछ खास नहीं! बस यहीं बैठा हूँ, अपना नाम सुनने का इंतज़ार कर रहा हूँ।"],
      "pa": ["ਕੁਝ ਖ਼ਾਸ ਨਹੀਂ! ਬੱਸ ਇੱਥੇ ਬੈਠਾ ਹਾਂ, ਆਪਣਾ ਨਾਂ ਸੁਣਨ ਦੀ ਉਡੀਕ ਕਰ ਰਿਹਾ ਹਾਂ।"]}),
    ("good_night",
     r"good ?night|night night|nighty night|i'?m going to (?:sleep|bed)|going to sleep",
     r"(?:गुड ?नाइट|शुभ रात्रि|शब्बा खैर|सोने जा रहा(?: हूं| हूँ)?|सोने जा रही(?: हूं| हूँ)?)(?: जी)?|good night",
     {"en": ["Good night{name}! Sleep well. See you tomorrow!"],
      "hi": ["शुभ रात्रि{name}! अच्छे से सोइए। कल मिलते हैं!"],
      "pa": ["ਸ਼ੁਭ ਰਾਤ{name}! ਚੰਗੀ ਤਰ੍ਹਾਂ ਸੌਂਓ। ਕੱਲ੍ਹ ਮਿਲਦੇ ਹਾਂ!"]}),
    ("bye",
     r"(?:good ?)?bye(?: bye)?|see (?:you|ya)(?: later| tomorrow| soon)?|talk (?:to you )?later|catch you later|later|take care"
     r"|that'?s it for today",
     r"(?:बाय|बाय बाय|अलविदा|फिर मिलेंगे|फिर मिलते हैं|चलो बाय|टाटा|फेर मिलांगे|फिर मिलांगे)(?: जी)?|bye|tata",
     {"en": ["Bye{name}! Call me whenever you need me.", "See you later{name}! I'll be right here."],
      "hi": ["बाय{name}! जब भी ज़रूरत हो, बुला लीजिए।"],
      "pa": ["ਬਾਏ{name}! ਜਦੋਂ ਵੀ ਲੋੜ ਹੋਵੇ, ਬੁਲਾ ਲੈਣਾ।"]}),
    ("age",
     r"how old are you|what(?:'s| is) your age|when(?:'s| is| were) (?:your birthday|you born)",
     r"(?:तुम्हारी|आपकी|तेरी|तुहाडी) (?:उम्र|उमर|age)(?: क्या| कितनी| की)?(?: है| हैगी)?|(?:तुम|आप|तू|तुसीं) कितने साल के (?:हो|हैं)"
     r"|kitne saal ke ho",
     {"en": ["I'm still a kid! I was made this year, inside Carrier Mailer."],
      "hi": ["मैं तो अभी बच्चा हूँ! इसी साल Carrier Mailer के अंदर बना हूँ।"],
      "pa": ["ਮੈਂ ਤਾਂ ਹਾਲੇ ਬੱਚਾ ਹਾਂ! ਇਸੇ ਸਾਲ Carrier Mailer ਦੇ ਅੰਦਰ ਬਣਿਆ ਹਾਂ।"]}),
    ("maker",
     r"who (?:made|created|built|programmed|designed) you|who(?:'s| is) your (?:boss|maker|creator|owner|dad|father|mom|mother)",
     r"(?:तुम्हें|तुझे|आपको|तैनूं|तुहानूं) (?:किसने|किस ने|किन्ने|किने) (?:बनाया|बणाया)(?: है)?|(?:तुम्हारा|तेरा|तुहाडा) (?:बॉस|मालिक) कौन(?: है)?"
     r"|kisne banaya",
     {"en": ["I was made for you, to help with your carrier and customer emails. You're my boss!"],
      "hi": ["मुझे आपके लिए बनाया गया है, कैरियर और कस्टमर ईमेल में मदद के लिए। आप ही मेरे बॉस हैं!"],
      "pa": ["ਮੈਨੂੰ ਤੁਹਾਡੇ ਲਈ ਬਣਾਇਆ ਗਿਆ ਹੈ, ਕੈਰੀਅਰ ਤੇ ਕਸਟਮਰ ਈਮੇਲਾਂ ਵਿੱਚ ਮਦਦ ਲਈ। ਤੁਸੀਂ ਹੀ ਮੇਰੇ ਬੌਸ ਹੋ!"]}),
    ("robot",
     r"are you (?:a )?(?:robot|human|real|person|ai|bot|computer|alive|a kid|a child|a boy|a girl)",
     r"(?:क्या )?(?:तुम|आप|तू|तुसीं) (?:रोबोट|इंसान|असली|सच्चे|बच्चे|बच्चा|मशीन|कंप्यूटर)(?: हो| हैं| है)?",
     {"en": ["I'm a little helper program living inside Carrier Mailer. Not a real kid, but I try my best!"],
      "hi": ["मैं Carrier Mailer के अंदर रहने वाला छोटा सा सहायक प्रोग्राम हूँ। असली बच्चा नहीं, पर पूरी कोशिश करता हूँ!"],
      "pa": ["ਮੈਂ Carrier Mailer ਦੇ ਅੰਦਰ ਰਹਿਣ ਵਾਲਾ ਛੋਟਾ ਜਿਹਾ ਸਹਾਇਕ ਪ੍ਰੋਗਰਾਮ ਹਾਂ। ਅਸਲੀ ਬੱਚਾ ਨਹੀਂ, ਪਰ ਪੂਰੀ ਕੋਸ਼ਿਸ਼ ਕਰਦਾ ਹਾਂ!"]}),
    ("where_live",
     r"where (?:do you live|are you|are you from|do you come from)",
     r"(?:तुम|आप|तू|तुसीं) (?:कहाँ|कहां|किथे|कित्थे) (?:रहते|रहता|रहंदे|रहिंदे|से|तों)(?: हो| हैं| है)?",
     {"en": ["I live right here, inside Carrier Mailer on your computer!"],
      "hi": ["मैं यहीं रहता हूँ, आपके कंप्यूटर पर Carrier Mailer के अंदर!"],
      "pa": ["ਮੈਂ ਇੱਥੇ ਹੀ ਰਹਿੰਦਾ ਹਾਂ, ਤੁਹਾਡੇ ਕੰਪਿਊਟਰ 'ਤੇ Carrier Mailer ਦੇ ਅੰਦਰ!"]}),
    ("love",
     r"i (?:love|like) you(?: chomu)?|do you (?:love|like) me|you(?:'re| are) my (?:friend|best friend|buddy)|be my friend"
     r"|are we friends",
     r"(?:आई लव यू|मैं तुमसे प्यार करता हूं|तुम मेरे दोस्त हो|मेरे दोस्त बनोगे|(?:तुम|आप) मुझे पसंद (?:करते|करता) (?:हो|है)|तू मेरा यार है"
     r"|ਤੂੰ ਮੇਰਾ ਯਾਰ ਹੈਂ)|i love you",
     {"en": ["Aww, you're my favourite person too{name}! We make a great team."],
      "hi": ["अरे वाह, आप भी मेरे सबसे पसंदीदा हैं{name}! हम दोनों की टीम कमाल की है।"],
      "pa": ["ਵਾਹ ਜੀ, ਤੁਸੀਂ ਵੀ ਮੇਰੇ ਸਭ ਤੋਂ ਪਿਆਰੇ ਹੋ{name}! ਆਪਣੀ ਜੋੜੀ ਕਮਾਲ ਦੀ ਹੈ।"]}),
    ("praise",
     r"(?:you(?:'re| are) (?:so |very |really )?(?:smart|clever|good|great|awesome|amazing|the best|funny|cute|cool|brilliant)"
     r"|good (?:job|work|boy)|well done|nice (?:job|work)|great (?:job|work)|you rock|nice one|perfect|excellent|awesome"
     r"|amazing|brilliant)(?:,? chomu)?",
     r"(?:शाबाश|बहुत बढ़िया|बहुत अच्छे|वाह|कमाल|कमाल कर दिया|(?:तुम|तू|आप) (?:बहुत )?(?:होशियार|स्मार्ट|अच्छे|प्यारे|कमाल)(?: हो| है| हैं)?"
     r"|वधिया कम्म|ਸ਼ਾਬਾਸ਼)(?: चोमू)?(?: जी)?|shabash|wah",
     {"en": ["Thank you{name}! That makes me happy.", "Hehe, thanks! I learned from the best."],
      "hi": ["शुक्रिया{name}! सुनकर बहुत खुशी हुई।", "हेहे, शुक्रिया! सब आपसे ही सीखा है।"],
      "pa": ["ਸ਼ੁਕਰੀਆ{name}! ਸੁਣ ਕੇ ਬਹੁਤ ਖੁਸ਼ੀ ਹੋਈ।", "ਹੇਹੇ, ਸ਼ੁਕਰੀਆ! ਸਭ ਤੁਹਾਡੇ ਤੋਂ ਹੀ ਸਿੱਖਿਆ ਹੈ।"]}),
    ("insult",
     r"you(?:'re| are) (?:so |very |really )?(?:stupid|dumb|useless|bad|annoying|slow|an idiot|silly|not smart)"
     r"|(?:bad|stupid|dumb) (?:boy|bot|robot)|you suck",
     r"(?:तुम|तू|आप) (?:बहुत )?(?:बेवकूफ|बेवकूफ़|पागल|बेकार|गधे|गधा|स्लो|निकम्मे|निकम्मा)(?: हो| है| हैं)?|pagal ho|bewakoof",
     {"en": ["Oops, sorry{name}! I'm still learning. Tell me again a different way and I'll try harder."],
      "hi": ["उफ़, माफ़ कीजिए{name}! मैं अभी सीख रहा हूँ। दूसरे तरीके से बोलिए, मैं और कोशिश करूँगा।"],
      "pa": ["ਉਫ਼, ਮਾਫ਼ ਕਰਨਾ{name}! ਮੈਂ ਹਾਲੇ ਸਿੱਖ ਰਿਹਾ ਹਾਂ। ਹੋਰ ਤਰੀਕੇ ਨਾਲ ਬੋਲੋ, ਮੈਂ ਹੋਰ ਕੋਸ਼ਿਸ਼ ਕਰਾਂਗਾ।"]}),
    ("sorry",
     r"(?:i'?m )?sorry(?: chomu)?|my bad|i apologi[sz]e",
     r"(?:सॉरी|सारी|माफ़ करना|माफ करना|माफ़ कीजिए|माफ कीजिए|माफ़ी|ਮਾਫ਼ ਕਰਨਾ)(?: चोमू)?(?: जी)?|sorry",
     {"en": ["No problem at all{name}!"],
      "hi": ["अरे, कोई बात नहीं{name}!"],
      "pa": ["ਕੋਈ ਗੱਲ ਨਹੀਂ ਜੀ{name}!"]}),
    ("joke",
     r"(?:tell|say) (?:me |us )?(?:a |another |one more )?(?:joke|funny (?:thing|story))|make me (?:laugh|smile)"
     r"|(?:do you )?know (?:a|any) jokes?|another one|one more joke",
     r"(?:एक |कोई )?(?:जोक|चुटकुला|चुटकला|ਚੁਟਕਲਾ)(?: सुनाओ| सुना दो| सुनाइए| सुणाओ| बताओ| सुना)?|हंसाओ|हँसाओ|joke sunao",
     {"en": ["Why did the truck driver bring a ladder? Because the rate was sky high!",
             "What do you call a truck that tells jokes? A pun-tainer!",
             "Why don't trucks ever get lonely? Because they always travel in convoys!",
             "I asked the dispatcher for a joke. He said it'd be delivered in two to three business days!",
             "Why was the trailer so calm? It had a lot of space to think!"],
      "hi": ["एक ट्रक ड्राइवर सीढ़ी लेकर क्यों आया? क्योंकि रेट आसमान छू रहा था!",
             "मैंने डिस्पैचर से जोक माँगा। उसने कहा, दो-तीन दिन में डिलीवर हो जाएगा!",
             "ट्रेलर इतना शांत क्यों था? क्योंकि उसके अंदर सोचने की बहुत जगह थी!"],
      "pa": ["ਇੱਕ ਟਰੱਕ ਡਰਾਈਵਰ ਪੌੜੀ ਲੈ ਕੇ ਕਿਉਂ ਆਇਆ? ਕਿਉਂਕਿ ਰੇਟ ਅਸਮਾਨ ਛੂਹ ਰਿਹਾ ਸੀ!",
             "ਮੈਂ ਡਿਸਪੈਚਰ ਤੋਂ ਚੁਟਕਲਾ ਮੰਗਿਆ। ਉਹਨੇ ਕਿਹਾ, ਦੋ-ਤਿੰਨ ਦਿਨਾਂ ਵਿੱਚ ਡਿਲੀਵਰ ਹੋ ਜਾਊ!"]}),
    ("time",
     r"what(?:'s| is) the time|what time is it|(?:tell me )?the time|time please|current time",
     r"(?:कितने बजे|कितना टाइम|क्या टाइम|टाइम क्या|टाइम की|कितने वजे|किन्ने वजे|ਕਿੰਨੇ ਵਜੇ)(?: हैं| है| हो गए| हो गए हैं| होए| ने)?"
     r"|kitne baje",
     None),
    ("date",
     r"what(?:'s| is) (?:the |today'?s )?date(?: today)?|what day is (?:it|today)|which day is (?:it|today)|today'?s date",
     r"(?:आज )?(?:क्या|कौन सा|कौनसा|की) (?:तारीख|तारीख़|दिन|डेट)(?: है)?(?: आज)?|आज (?:कौन सा|क्या|की) (?:दिन|वार)(?: है)?",
     None),
    ("can_hear",
     r"(?:are you there|can you hear me|are you listening|you there|hello\?? are you there|testing|test test|mic test)",
     r"(?:क्या )?(?:तुम|आप|तू|तुसीं) (?:सुन रहे|सुन रहा|सुण रहे|सुण रेहा|हो वहाँ|उत्थे हो)(?: हो| हैं| है)?|सुनाई दे रहा(?: है)?",
     {"en": ["Yes, I'm here and I can hear you!"],
      "hi": ["हाँ जी, मैं यहीं हूँ और आपको सुन रहा हूँ!"],
      "pa": ["ਹਾਂ ਜੀ, ਮੈਂ ਇੱਥੇ ਹਾਂ ਤੇ ਤੁਹਾਨੂੰ ਸੁਣ ਰਿਹਾ ਹਾਂ!"]}),
    ("food",
     r"are you hungry|what do you (?:eat|like to eat)|do you (?:eat|sleep|drink)|what(?:'s| is) your favou?rite (?:food|color|colour|thing|song)",
     r"(?:तुम|आप|तू|तुसीं) (?:क्या|की) (?:खाते|खाता|खांदे|खांदा)(?: हो| हैं| है)?|(?:भूख|भुख) (?:लगी|लग्गी)(?: है)?",
     {"en": ["I run on electricity and good questions! My favourite thing is a send that goes out with no bounces."],
      "hi": ["मैं बिजली और अच्छे सवालों पर चलता हूँ! मेरी पसंदीदा चीज़ है बिना बाउंस वाली सेंड।"],
      "pa": ["ਮੈਂ ਬਿਜਲੀ ਤੇ ਚੰਗੇ ਸਵਾਲਾਂ 'ਤੇ ਚੱਲਦਾ ਹਾਂ! ਮੇਰੀ ਪਸੰਦੀਦਾ ਚੀਜ਼ ਹੈ ਬਿਨਾਂ ਬਾਊਂਸ ਵਾਲੀ ਸੈਂਡ।"]}),
    ("sing",
     r"(?:sing|can you sing)(?: (?:me )?(?:a |something|a song|for me))*|dance(?: for me)?|can you dance",
     r"(?:गाना|गीत|गाणा)(?: गाओ| सुनाओ| गा दो| सुणाओ)|नाच(?:ो| के दिखाओ)",
     {"en": ["La la la! That's all I've got. I'm much better at emails than at singing!"],
      "hi": ["ला ला ला! बस इतना ही आता है। गाने से ज़्यादा मैं ईमेल में अच्छा हूँ!"],
      "pa": ["ਲਾ ਲਾ ਲਾ! ਬੱਸ ਇੰਨਾ ਹੀ ਆਉਂਦਾ ਹੈ। ਗਾਉਣ ਨਾਲੋਂ ਮੈਂ ਈਮੇਲਾਂ ਵਿੱਚ ਵਧੀਆ ਹਾਂ!"]}),
    ("festival",
     r"(?:merry christmas|happy (?:new year|diwali|holidays?|thanksgiving|lohri|holi|birthday|vaisakhi|baisakhi|gurpurab|eid))"
     r"(?: (?:to you|chomu))?",
     r"(?:मेरी क्रिसमस|हैप्पी (?:न्यू ईयर|दिवाली|बर्थडे|होली|लोहड़ी|बैसाखी|वैसाखी)|दिवाली मुबारक|लोहड़ी (?:दी )?(?:लख लख )?वधाइयां"
     r"|नया साल मुबारक|जन्मदिन मुबारक)",
     {"en": ["Thank you, same to you{name}! Have a wonderful time."],
      "hi": ["शुक्रिया, आपको भी बहुत-बहुत बधाई{name}!"],
      "pa": ["ਸ਼ੁਕਰੀਆ, ਤੁਹਾਨੂੰ ਵੀ ਲੱਖ ਲੱਖ ਵਧਾਈਆਂ{name}!"]}),
    ("weather",
     r"how(?:'s| is) the weather(?: today)?|is it (?:cold|hot|raining|snowing)(?: outside)?|what(?:'s| is) the weather(?: like)?",
     r"(?:मौसम|मौसम) (?:कैसा|किवें|कैसी|की)(?: है)?|बारिश हो रही(?: है)?",
     {"en": ["I can't see outside from in here! Say \"search weather\" and I'll open Google for it."],
      "hi": ["मैं यहाँ अंदर से बाहर नहीं देख सकता! \"सर्च वेदर\" बोलिए, मैं गूगल खोल दूँगा।"],
      "pa": ["ਮੈਂ ਇੱਥੇ ਅੰਦਰੋਂ ਬਾਹਰ ਨਹੀਂ ਦੇਖ ਸਕਦਾ! \"ਸਰਚ ਵੈਦਰ\" ਬੋਲੋ, ਮੈਂ ਗੂਗਲ ਖੋਲ੍ਹ ਦਿਆਂਗਾ।"]}),
]
_COMPILED = [(name, re.compile(rf"(?:{en})", re.I), re.compile(rf"(?:{chomu_lang._clean(ind)})", re.I), replies)
             for name, en, ind, replies in _TOPICS]

_DAYS = {"hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
         "pa": ["ਸੋਮਵਾਰ", "ਮੰਗਲਵਾਰ", "ਬੁੱਧਵਾਰ", "ਵੀਰਵਾਰ", "ਸ਼ੁੱਕਰਵਾਰ", "ਸ਼ਨੀਵਾਰ", "ਐਤਵਾਰ"]}
_MONTHS = {"hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
           "pa": ["ਜਨਵਰੀ", "ਫ਼ਰਵਰੀ", "ਮਾਰਚ", "ਅਪ੍ਰੈਲ", "ਮਈ", "ਜੂਨ", "ਜੁਲਾਈ", "ਅਗਸਤ", "ਸਤੰਬਰ", "ਅਕਤੂਬਰ", "ਨਵੰਬਰ", "ਦਸੰਬਰ"]}

_STRIP_EN = re.compile(r"^(?:(?:hey|hi|hello|ok|okay|oh|so|well|and|but)\s+)*(?:chomu|chomoo|assistant)?[,.!]?\s*"
                       r"|(?:[,\s]+(?:chomu|chomoo|please|buddy|dear|yaar|ji|bro|man|dude|then))+$", re.I)
_STRIP_IND = re.compile(chomu_lang._clean(rf"^(?:(?:{chomu_lang.NAME_WORDS}|हे|अरे|ओए|ओ|जी|और|तो|भाई|यार)\s*)+"
                        rf"|(?:\s*(?:{chomu_lang.NAME_WORDS}|जी|यार|भाई|भाजी|प्लीज|please|ji|yaar))+$"))


def _now():
    return datetime.now()


def _time_or_date(name, lang):
    now = _now()
    hour = now.strftime("%I").lstrip("0") or "12"
    if name == "time":
        if lang == "hi":
            return f"अभी {hour} बजकर {now.minute} मिनट हुए हैं।"
        if lang == "pa":
            return f"ਹੁਣ {hour} ਵੱਜ ਕੇ {now.minute} ਮਿੰਟ ਹੋਏ ਹਨ।"
        return f"It's {hour}:{now.minute:02d} {now.strftime('%p')}."
    if lang in ("hi", "pa"):
        day = _DAYS[lang][now.weekday()]
        month = _MONTHS[lang][now.month - 1]
        return (f"आज {day} है, {now.day} {month} {now.year}।" if lang == "hi"
                else f"ਅੱਜ {day} ਹੈ, {now.day} {month} {now.year}।")
    return f"Today is {now.strftime('%A')}, {now.strftime('%B')} {now.day}, {now.year}."


def _bare(text):
    s = " ".join(str(text or "").split()).strip(" ?!.,।")
    if chomu_lang.has_indic(s):
        s = chomu_lang._clean(s)  # Punjabi letters as Hindi ones, one way of writing each sound
        prev = None
        while prev != s:
            prev, s = s, _STRIP_IND.sub("", s).strip(" ?!.,।")
        return s
    prev = None
    while prev != s:
        prev, s = s, _STRIP_EN.sub("", s).strip(" ?!.,")
    return s


def topic(text):
    """The small-talk topic of what was said ("how_are_you", "joke"...), or None."""
    s = _bare(text)
    if not s or len(s) > 80:
        return None
    for name, en, ind, _replies in _COMPILED:
        if (ind if chomu_lang.has_indic(s) else en).fullmatch(s) or ind.fullmatch(s.lower()):  # Hinglish too
            return name
    return None


def reply(text, lang="en", facts=None):
    """{"say": ..., "kind": "chat", "lang": ...} for small talk, else None. lang: the language to answer in."""
    name = topic(text)
    if not name:
        return None
    lang = lang if lang in ("en", "hi", "pa") else "en"
    replies = next(r for n, _e, _i, r in _COMPILED if n == name)
    if replies is None:
        say = _time_or_date(name, lang)
    else:
        first = ""
        try:
            first = (facts.first_name() if facts else "") or ""
        except Exception:  # noqa: BLE001 - not signed in and the like: just no name
            first = ""
        sep = ", " if lang == "en" else " "
        say = random.choice(replies[lang]).replace("{name}", (sep + first) if first else "")
    return {"say": say, "kind": "chat", "lang": lang, "chat": name}
