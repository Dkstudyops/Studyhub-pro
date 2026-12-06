/* =====================================================================
   data/lang_questions.js
   BPSC TRE 3.0 (Class 11-12 Chemistry paper, Booklet Series E)
   Part-I Language (Qualifying): English E-1..E-8 + Hindi H-9..H-30
   Total: 30 questions, bilingual (EN/HI), 5 options each (A-E)
   correct index: 0=A, 1=B, 2=C, 3=D (More than one), 4=E (None)
   Loads AFTER data/questions.js and BEFORE js/app.js
   ===================================================================== */
(function () {
  "use strict";

  // ---------- Passages (shared by several questions) ----------
  var P = {
    kerala: {
      en: "Passage: Kerala is just the place for you if you love variety. There is something here to please everyone. You are sure to fall in love with the serene beauty of Kerala's magical backwaters. When you have experienced that, you can sample the excitement of Kerala's bustling cities or retreat into the villages to see at first-hand how time can stand still. Better still, take a trip to the spice gardens in the hills, to inhale the fragrance of fresh cardamoms. If that makes your tastebuds tingle and fills you with dreams of food, you need not worry. Kerala's cuisine is known for its spicy hot flavours. The coconut and the spices give the food - especially the seafood - a pungency that is enhanced by tamarind. Your meal would be incomplete without appam, rasam, fish curry and some delicious payasam. To wash it down, sip the naturally refreshing water of a tender coconut. And when you have had your fill, move into the markets to shop for gold, handicrafts, spices, cashew nuts and coffee. Bargain-hunters will never have a problem since English is spoken and understood everywhere in Kerala.",
      hi: "गद्यांश: यदि आपको विविधता पसंद है तो केरल आपके लिए एकदम सही जगह है। यहाँ हर किसी को खुश करने के लिए कुछ न कुछ है। केरल के जादुई बैकवॉटर्स की शांत सुंदरता से आपको ज़रूर प्यार हो जाएगा। इसका अनुभव लेने के बाद आप केरल के चहल-पहल भरे शहरों का रोमांच चख सकते हैं, या गाँवों में जाकर अपनी आँखों से देख सकते हैं कि समय कैसे ठहर जाता है। इससे भी बेहतर, पहाड़ियों में मसालों के बागानों की यात्रा करें और ताज़ा इलायची की खुशबू लें। यदि इससे आपकी स्वाद-कलिकाएँ जाग उठें और आप खाने के सपने देखने लगें, तो चिंता न करें। केरल का भोजन अपने तीखे-मसालेदार स्वाद के लिए जाना जाता है। नारियल और मसाले भोजन को, विशेषकर समुद्री भोजन को, एक तीखापन देते हैं जिसे इमली और बढ़ा देती है। अप्पम, रसम, फिश करी और स्वादिष्ट पायसम के बिना आपका भोजन अधूरा रहेगा। इसे पचाने के लिए कोमल नारियल का स्वाभाविक रूप से ताज़गी देने वाला पानी पिएँ। और जब आपका पेट भर जाए, तो बाज़ारों में जाकर सोना, हस्तशिल्प, मसाले, काजू और कॉफ़ी खरीदें। मोलभाव करने वालों को कभी कोई समस्या नहीं होगी क्योंकि केरल में हर जगह अंग्रेज़ी बोली और समझी जाती है।"
    },
    ratan: {
      en: "Passage: Ratan and Ajay were students of the same school. Ratan was poor and Ajay was rich. Though poor, Ratan was sharp in studies. All the teachers were pleased with his behaviour. In contrast, Ajay was very naughty. Instead of studying, he took more interest in playing and mischief. Ratan and Ajay were close friends. Therefore Ratan used to advise Ajay to become a good student. Ajay did not listen to the teachers. Once, getting angry with Ratan, Ajay was running away. Ratan ran after him and tried to stop him. Just then he fell under a motor car.",
      hi: "गद्यांश: रतन और अजय एक ही स्कूल के छात्र थे। रतन गरीब था और अजय धनी। रतन गरीब होकर भी पढ़ने में तेज था। सभी शिक्षक उसके व्यवहार से प्रसन्न रहते थे। इसके विपरीत अजय बहुत नटखट था। पढ़ने के बदले खेलने-कूदने और बदमाशी में अधिक मन लगाता था। रतन और अजय दिली दोस्त थे। इसलिए रतन अजय को अच्छा छात्र बनने के लिए सलाह देता था। अजय शिक्षकों की बात नहीं मानता था। एक बार रतन से नाराज होकर अजय भाग रहा था। रतन ने दौड़कर अजय को रोकना चाहा। इतने ही में एक मोटर के नीचे वह गिर गया।"
    },
    shivaji: {
      en: "Passage: Shivaji was one of the great heroes of India. His aim was even higher than that of Maharana Pratap. He was successful in his endeavours. He was not merely a hero but also a good statesman. He filled the people with the feeling of one nation and established the Maratha state. Though a staunch Hindu, he respected the religion and culture of others. Because of his good qualities everyone respected him. We should learn lessons from his life.",
      hi: "गद्यांश: शिवाजी भारत के महान् वीरों में से एक थे। उनका उद्देश्य महाराणा प्रताप के उद्देश्य से भी उच्च था। वे अपने कार्यों में सफल रहे। वे केवल वीर ही नहीं, बल्कि एक अच्छे राजनीतिज्ञ भी थे। उन्होंने लोगों में एक राष्ट्र की भावना भर दी और मराठा राज्य की स्थापना की। वे कट्टर हिन्दू थे तो भी दूसरे के धर्म और संस्कृति का आदर करते थे। उनके अच्छे गुणों के कारण सभी लोग उनका आदर करते थे। हम लोगों को उनके जीवन से शिक्षा लेनी चाहिए।"
    }
  };

  var EXTRA_EN = ["More than one of the above", "None of the above"];
  var EXTRA_HI = ["उपर्युक्त में से एक से अधिक", "उपर्युक्त में से कोई नहीं"];

  // ---------- Builder (produces the exact schema object) ----------
  function Q(o) {
    var qen = (o.p ? P[o.p].en + "\n\n" : "") + o.qen;
    var qhi = (o.p ? P[o.p].hi + "\n\n" : "") + o.qhi;
    return {
      id: o.id,
      subject: o.subject,
      topic: o.topic,
      exams: ["BPSC TRE 3.0"],
      stage: "Written Exam",
      difficulty: o.d || "Easy",
      year: "2024",
      shift: "Set-E",
      q: { en: qen, hi: qhi },
      options: {
        en: o.oen.concat(EXTRA_EN),
        hi: o.ohi.concat(EXTRA_HI)
      },
      correct: o.c,
      explanation: { en: o.xen, hi: o.xhi }
    };
  }

  var EN = "English Language";
  var HI = "Hindi Language";

  var LANG_QUESTIONS = [

    /* ===================== ENGLISH (E-1 to E-8) ===================== */
    Q({ id: "tre3_chem_e1", subject: EN, topic: "Reading Comprehension", p: "kerala", d: "Moderate",
      qen: "E-1. Why is Kerala just the place for you if you love variety?",
      qhi: "E-1. यदि आपको विविधता पसंद है तो केरल आपके लिए एकदम सही जगह क्यों है?",
      oen: ["There is something here to please everyone", "Kerala has magical backwaters", "Kerala is very boring"],
      ohi: ["यहाँ हर किसी को खुश करने के लिए कुछ न कुछ है", "केरल में जादुई बैकवॉटर्स हैं", "केरल बहुत उबाऊ है"],
      c: 0,
      xen: "The passage states directly: 'There is something here to please everyone.' (Backwaters are only one example of the variety.)",
      xhi: "गद्यांश में सीधे कहा गया है कि यहाँ हर किसी को खुश करने के लिए कुछ न कुछ है। (बैकवॉटर्स विविधता का केवल एक उदाहरण हैं।)" }),

    Q({ id: "tre3_chem_e2", subject: EN, topic: "Reading Comprehension", p: "kerala",
      qen: "E-2. Why should you take a trip to the spice gardens in the hills?",
      qhi: "E-2. आपको पहाड़ियों में मसालों के बागानों की यात्रा क्यों करनी चाहिए?",
      oen: ["To count the spices that are grown there", "To buy some spices", "To inhale the fragrance of fresh cardamoms"],
      ohi: ["वहाँ उगाए जाने वाले मसालों को गिनने के लिए", "कुछ मसाले खरीदने के लिए", "ताज़ा इलायची की खुशबू लेने के लिए"],
      c: 2,
      xen: "The passage says to visit the spice gardens 'to inhale the fragrance of fresh cardamoms'.",
      xhi: "गद्यांश के अनुसार मसालों के बागानों में ताज़ा इलायची की खुशबू लेने के लिए जाना चाहिए।" }),

    Q({ id: "tre3_chem_e3", subject: EN, topic: "Reading Comprehension", p: "kerala",
      qen: "E-3. What is Kerala's cuisine known for?",
      qhi: "E-3. केरल का भोजन किसके लिए जाना जाता है?",
      oen: ["For its bad taste", "For being bland", "For its spicy hot flavours"],
      ohi: ["अपने खराब स्वाद के लिए", "फीका होने के लिए", "अपने तीखे-मसालेदार स्वाद के लिए"],
      c: 2,
      xen: "Kerala's cuisine is known for its spicy hot flavours.",
      xhi: "केरल का भोजन अपने तीखे-मसालेदार स्वाद के लिए जाना जाता है।" }),

    Q({ id: "tre3_chem_e4", subject: EN, topic: "Reading Comprehension", p: "kerala", d: "Moderate",
      qen: "E-4. What gives sea food its pungency?",
      qhi: "E-4. समुद्री भोजन को तीखापन किससे मिलता है?",
      oen: ["Coconut and spices", "Coconut & spices enhanced by tamarind", "Addition of cocacola"],
      ohi: ["नारियल और मसालों से", "नारियल और मसालों से, जिसे इमली बढ़ाती है", "कोकाकोला मिलाने से"],
      c: 3,
      xen: "Coconut and spices give the pungency, and tamarind enhances it. Options A and B are both consistent with the passage, so 'More than one of the above'. (Verify with the official answer key.)",
      xhi: "नारियल और मसाले तीखापन देते हैं और इमली उसे बढ़ाती है। विकल्प A और B दोनों गद्यांश से मेल खाते हैं, इसलिए उत्तर 'उपर्युक्त में से एक से अधिक'। (आधिकारिक उत्तर-कुंजी से मिलान कर लें।)" }),

    Q({ id: "tre3_chem_e5", subject: EN, topic: "Reading Comprehension", p: "kerala",
      qen: "E-5. Why would foreign bargain-hunter visitors never face a problem in Kerala?",
      qhi: "E-5. केरल में विदेशी मोलभाव करने वाले पर्यटकों को कभी समस्या क्यों नहीं होगी?",
      oen: ["Many foreign languages are spoken in Kerala", "Hindi is the language of communication in the cities of Kerala", "English is spoken and understood everywhere in Kerala"],
      ohi: ["केरल में कई विदेशी भाषाएँ बोली जाती हैं", "केरल के शहरों में हिंदी संवाद की भाषा है", "केरल में हर जगह अंग्रेज़ी बोली और समझी जाती है"],
      c: 2,
      xen: "Bargain-hunters never have a problem since English is spoken and understood everywhere in Kerala.",
      xhi: "मोलभाव करने वालों को समस्या नहीं होती क्योंकि केरल में हर जगह अंग्रेज़ी बोली और समझी जाती है।" }),

    Q({ id: "tre3_chem_e6", subject: EN, topic: "Articles", 
      qen: "E-6. Fill in the blank with a suitable article: If you reach _____ Airport on time, you will catch the flight.",
      qhi: "E-6. उचित आर्टिकल से रिक्त स्थान भरिए: If you reach _____ Airport on time, you will catch the flight. (यदि आप समय पर ___ हवाई अड्डे पहुँचते हैं, तो आप उड़ान पकड़ लेंगे।)",
      oen: ["a", "an", "the"],
      ohi: ["a", "an", "the"],
      c: 2,
      xen: "'The' is used because a specific, known airport is meant (the airport you are travelling from).",
      xhi: "यहाँ किसी विशिष्ट, ज्ञात हवाई अड्डे की बात है, इसलिए 'the' का प्रयोग होता है।" }),

    Q({ id: "tre3_chem_e7", subject: EN, topic: "Articles",
      qen: "E-7. Fill in the blank with a suitable article: You should go for ____ early morning walk.",
      qhi: "E-7. उचित आर्टिकल से रिक्त स्थान भरिए: You should go for ____ early morning walk. (आपको ___ सुबह-सुबह की सैर के लिए जाना चाहिए।)",
      oen: ["the", "a", "an"],
      ohi: ["the", "a", "an"],
      c: 2,
      xen: "'Early' begins with a vowel sound (/ɜː/), so 'an' is used: 'an early morning walk'.",
      xhi: "'Early' का उच्चारण स्वर-ध्वनि (/ɜː/) से शुरू होता है, इसलिए 'an' आएगा: 'an early morning walk'।" }),

    Q({ id: "tre3_chem_e8", subject: EN, topic: "Calendar / Day Calculation",
      qen: "E-8. If 30th April is Tuesday, what day of the week would be 10th May?",
      qhi: "E-8. यदि 30 अप्रैल मंगलवार है, तो 10 मई को सप्ताह का कौन-सा दिन होगा?",
      oen: ["Monday", "Thursday", "Saturday"],
      ohi: ["सोमवार", "गुरुवार", "शनिवार"],
      c: 4,
      xen: "30 April to 10 May = 10 days later. 10 mod 7 = 3, so Tuesday + 3 = Friday. Friday is not among A, B, C, hence 'None of the above'.",
      xhi: "30 अप्रैल से 10 मई तक 10 दिन का अंतर है। 10 mod 7 = 3, इसलिए मंगलवार + 3 = शुक्रवार। शुक्रवार विकल्प A, B, C में नहीं है, अतः 'उपर्युक्त में से कोई नहीं'।" }),

    /* ===================== HINDI (H-9 to H-30) ===================== */
    Q({ id: "tre3_chem_h9", subject: HI, topic: "अपठित गद्यांश", p: "ratan",
      qen: "H-9. Why did Ratan try to stop Ajay by running after him?",
      qhi: "H-9. रतन ने दौड़कर अजय को क्यों रोकना चाहा?",
      oen: ["Ratan loved Ajay", "Ratan and Ajay studied in the same school", "Once, angry with Ratan, Ajay was running away"],
      ohi: ["रतन अजय से प्यार करता था", "रतन और अजय एक ही स्कूल में पढ़ते थे", "एक बार रतन से नाराज होकर अजय भाग रहा था"],
      c: 2,
      xen: "The passage says Ajay was running away after getting angry with Ratan, and Ratan ran to stop him.",
      xhi: "गद्यांश के अनुसार अजय रतन से नाराज होकर भाग रहा था, इसीलिए रतन ने दौड़कर उसे रोकना चाहा।" }),

    Q({ id: "tre3_chem_h10", subject: HI, topic: "अपठित गद्यांश", p: "ratan",
      qen: "H-10. Why did Ratan advise Ajay to become a good student?",
      qhi: "H-10. रतन अजय को अच्छा छात्र बनने के लिए क्यों सलाह देता था?",
      oen: ["Because they were close friends", "Because they studied in one school", "Because they were brothers"],
      ohi: ["दिली दोस्त होने के कारण", "एक स्कूल में पढ़ने के कारण", "भाई होने के कारण"],
      c: 0,
      xen: "'Ratan and Ajay were close friends. Therefore Ratan advised him.'",
      xhi: "'रतन और अजय दिली दोस्त थे, इसलिए रतन उसे सलाह देता था।'" }),

    Q({ id: "tre3_chem_h11", subject: HI, topic: "अपठित गद्यांश", p: "ratan", d: "Moderate",
      qen: "H-11. What kind of student was Ratan?",
      qhi: "H-11. रतन कैसा छात्र था?",
      oen: ["Poor", "Sharp in studies", "Sensible"],
      ohi: ["गरीब", "पढ़ने में तेज", "समझदार"],
      c: 3,
      xen: "The passage says Ratan was poor and also sharp in studies, so both A and B are correct.",
      xhi: "गद्यांश में रतन को गरीब तथा पढ़ने में तेज दोनों बताया गया है, इसलिए A और B दोनों सही हैं।" }),

    Q({ id: "tre3_chem_h12", subject: HI, topic: "अपठित गद्यांश", p: "ratan", d: "Moderate",
      qen: "H-12. What were Ratan and Ajay to each other?",
      qhi: "H-12. रतन और अजय आपस में क्या थे?",
      oen: ["Friends", "Close friends", "Brothers"],
      ohi: ["दोस्त", "दिली दोस्त", "भाई"],
      c: 3,
      xen: "They were close friends, which also means friends; A and B both hold. (Verify with the official answer key.)",
      xhi: "वे दिली दोस्त थे, जो दोस्त भी हैं; इसलिए A और B दोनों सही हैं। (आधिकारिक उत्तर-कुंजी से मिलान कर लें।)" }),

    Q({ id: "tre3_chem_h13", subject: HI, topic: "अपठित गद्यांश", p: "ratan",
      qen: "H-13. Why were all the teachers pleased with Ratan?",
      qhi: "H-13. सभी शिक्षक रतन से क्यों प्रसन्न रहते थे?",
      oen: ["Because of Ratan's poverty", "Because Ratan was hard-working", "Because of Ratan's behaviour"],
      ohi: ["रतन की निर्धनता के कारण", "रतन के परिश्रमी होने के कारण", "रतन के व्यवहार के कारण"],
      c: 2,
      xen: "'All the teachers were pleased with his behaviour.'",
      xhi: "'सभी शिक्षक उसके व्यवहार से प्रसन्न रहते थे।'" }),

    Q({ id: "tre3_chem_h14", subject: HI, topic: "अपठित गद्यांश", p: "ratan", d: "Moderate",
      qen: "H-14. What did Ajay take more interest in?",
      qhi: "H-14. अजय किस काम में अधिक मन लगाता था?",
      oen: ["Quarrelling", "Studying", "Running"],
      ohi: ["झगड़ने में", "पढ़ने में", "दौड़ने में"],
      c: 4,
      xen: "Ajay took more interest in playing and mischief; none of A, B, C states this.",
      xhi: "अजय खेलने-कूदने और बदमाशी में अधिक मन लगाता था; यह विकल्प A, B, C में नहीं है।" }),

    Q({ id: "tre3_chem_h15", subject: HI, topic: "अपठित गद्यांश", p: "shivaji",
      qen: "H-15. Besides being a hero, what else was Shivaji?",
      qhi: "H-15. शिवाजी वीर होने के साथ और क्या थे?",
      oen: ["A good statesman", "An excellent thinker", "A skilled emperor"],
      ohi: ["एक अच्छे राजनीतिज्ञ", "श्रेष्ठ विचारक", "कुशल सम्राट"],
      c: 0,
      xen: "'He was not merely a hero but also a good statesman.'",
      xhi: "'वे केवल वीर ही नहीं, बल्कि एक अच्छे राजनीतिज्ञ भी थे।'" }),

    Q({ id: "tre3_chem_h16", subject: HI, topic: "अपठित गद्यांश", p: "shivaji",
      qen: "H-16. What feeling did Shivaji instill in the people?",
      qhi: "H-16. शिवाजी ने लोगों में कौन सी भावना भर दी?",
      oen: ["Of Hindutva", "Of one nation", "Of bravery"],
      ohi: ["हिन्दुत्व की", "एक राष्ट्र की", "वीरता की"],
      c: 1,
      xen: "He filled the people with the feeling of 'one nation' (ek rashtra).",
      xhi: "उन्होंने लोगों में 'एक राष्ट्र' की भावना भर दी।" }),

    Q({ id: "tre3_chem_h17", subject: HI, topic: "अपठित गद्यांश", p: "shivaji", d: "Moderate",
      qen: "H-17. Who was Shivaji?",
      qhi: "H-17. शिवाजी कौन थे?",
      oen: ["A valiant warrior of India", "One of the great heroes of India", "The great emperor of India"],
      ohi: ["भारत का पराक्रमी योद्धा", "भारत के महान् वीरों में से एक", "भारत का महान् सम्राट्"],
      c: 1,
      xen: "The passage's first line: 'Shivaji was one of the great heroes of India.'",
      xhi: "गद्यांश की पहली पंक्ति: 'शिवाजी भारत के महान् वीरों में से एक थे।'" }),

    Q({ id: "tre3_chem_h18", subject: HI, topic: "अपठित गद्यांश", p: "shivaji",
      qen: "H-18. Why did people respect Shivaji?",
      qhi: "H-18. लोग शिवाजी का आदर क्यों करते थे?",
      oen: ["Because of his bravery", "Because he was a staunch Hindu", "Because of his good qualities"],
      ohi: ["उनकी वीरता के कारण", "कट्टर हिन्दू होने के कारण", "उनके अच्छे गुणों के कारण"],
      c: 2,
      xen: "'Because of his good qualities everyone respected him.'",
      xhi: "'उनके अच्छे गुणों के कारण सभी लोग उनका आदर करते थे।'" }),

    Q({ id: "tre3_chem_h19", subject: HI, topic: "अपठित गद्यांश", p: "shivaji", d: "Moderate",
      qen: "H-19. Among these, the meaning of the word 'Rajneetigya' (politician/statesman) is –",
      qhi: "H-19. इनमें 'राजनीतिज्ञ' शब्द का अर्थ है –",
      oen: ["The policy by which a state is run", "The policy by which governance is run", "Policy related to politics"],
      ohi: ["वह नीति जिससे राज्य का संचालन होता है", "वह नीति जिससे शासन का संचालन होता है", "राजनीति से सम्बन्धित नीति"],
      c: 3,
      xen: "Options A and B both describe the same idea (running the state/governance), so 'More than one of the above'. (Verify with the official answer key.)",
      xhi: "विकल्प A और B दोनों एक ही भाव (राज्य/शासन का संचालन) बताते हैं, इसलिए 'उपर्युक्त में से एक से अधिक'। (आधिकारिक उत्तर-कुंजी से मिलान कर लें।)" }),

    Q({ id: "tre3_chem_h20", subject: HI, topic: "अपठित गद्यांश", p: "shivaji", d: "Moderate",
      qen: "H-20. Among these, the title of the unseen passage is –",
      qhi: "H-20. इनमें अपठित गद्यांश का शीर्षक है –",
      oen: ["Shivaji's national consciousness", "The life of Shivaji", "The valour of Shivaji"],
      ohi: ["शिवाजी की राष्ट्रीय चेतना", "शिवाजी का जीवन", "शिवाजी का पराक्रम"],
      c: 1,
      xen: "The passage covers his heroism, statesmanship, qualities and ends with learning from 'his life', so 'The life of Shivaji' fits best.",
      xhi: "गद्यांश में उनकी वीरता, राजनीति-कौशल और गुणों का वर्णन है तथा अंत में 'उनके जीवन' से शिक्षा लेने को कहा गया है, इसलिए 'शिवाजी का जीवन' सबसे उपयुक्त शीर्षक है।" }),

    Q({ id: "tre3_chem_h21", subject: HI, topic: "संज्ञा",
      qen: "H-21. Among these, the proper noun (Vyaktivachak Sangya) is –",
      qhi: "H-21. इनमें व्यक्तिवाचक संज्ञा है –",
      oen: ["River (nadi)", "Ganga", "Brahmaputra"],
      ohi: ["नदी", "गंगा", "ब्रह्मपुत्र"],
      c: 3,
      xen: "'Nadi' is a common noun; 'Ganga' and 'Brahmaputra' are names of specific rivers, i.e. proper nouns. So B and C.",
      xhi: "'नदी' जातिवाचक संज्ञा है; 'गंगा' और 'ब्रह्मपुत्र' विशिष्ट नाम होने से व्यक्तिवाचक संज्ञाएँ हैं। अतः B और C।" }),

    Q({ id: "tre3_chem_h22", subject: HI, topic: "सर्वनाम",
      qen: "H-22. Among these, the first-person pronoun (Uttam Purush Sarvanam) is –",
      qhi: "H-22. इनमें उत्तमपुरुष सर्वनाम है –",
      oen: ["Main (I)", "Tu (you, informal)", "Vah (he/she/that)"],
      ohi: ["मैं", "तू", "वह"],
      c: 0,
      xen: "'Main' (I) is first person; 'tu' is second person; 'vah' is third person.",
      xhi: "'मैं' उत्तमपुरुष है; 'तू' मध्यमपुरुष और 'वह' अन्यपुरुष सर्वनाम है।" }),

    Q({ id: "tre3_chem_h23", subject: HI, topic: "कारक",
      qen: "H-23. In the sentence 'दुकान पर कोई नहीं था।', which case (karak) marker is used?",
      qhi: "H-23. 'दुकान पर कोई नहीं था।' वाक्य में किस कारक का चिह्न प्रयुक्त हुआ है?",
      oen: ["Ablative (Apadan karak)", "Genitive (Sambandh karak)", "Locative (Adhikaran karak)"],
      ohi: ["अपादानकारक", "सम्बन्धकारक", "अधिकरण कारक"],
      c: 2,
      xen: "'Par' (on/at) shows location, which is the Adhikaran (locative) karak.",
      xhi: "'पर' स्थान/आधार का बोध कराता है, जो अधिकरण कारक का चिह्न है।" }),

    Q({ id: "tre3_chem_h24", subject: HI, topic: "शब्द-भेद (तत्सम-तद्भव)",
      qen: "H-24. Among these, the Tatsam word is –",
      qhi: "H-24. इनमें तत्सम शब्द है –",
      oen: ["Bachcha", "Pushp", "Chaudah"],
      ohi: ["बच्चा", "पुष्प", "चौदह"],
      c: 1,
      xen: "'Pushp' is a pure Sanskrit-origin (Tatsam) word; 'bachcha' and 'chaudah' are Tadbhav/desi forms.",
      xhi: "'पुष्प' संस्कृत से ज्यों का त्यों आया तत्सम शब्द है; 'बच्चा' और 'चौदह' तद्भव/देशज रूप हैं।" }),

    Q({ id: "tre3_chem_h25", subject: HI, topic: "शब्द शुद्धि", d: "Moderate",
      qen: "H-25. Among these, the correctly spelt word is –",
      qhi: "H-25. इनमें शुद्ध शब्द है –",
      oen: ["निरपराधी", "प्रमाणिक", "महत्व"],
      ohi: ["निरपराधी", "प्रमाणिक", "महत्व"],
      c: 2,
      xen: "'Nirapradhi' should be 'Niraparadh' and 'Pramanik' should be 'Pramanik (प्रामाणिक)'; 'Mahatva' is the accepted form among the options. (Strict form is 'महत्त्व'; verify with the official key.)",
      xhi: "'निरपराधी' का शुद्ध रूप 'निरपराध' और 'प्रमाणिक' का शुद्ध रूप 'प्रामाणिक' है; दिए गए विकल्पों में 'महत्व' स्वीकृत रूप है। (मानक रूप 'महत्त्व' है; आधिकारिक उत्तर-कुंजी से मिलान कर लें।)" }),

    Q({ id: "tre3_chem_h26", subject: HI, topic: "विलोम शब्द", d: "Moderate",
      qen: "H-26. Among these, the antonym of 'Utkrisht' (excellent) is –",
      qhi: "H-26. इनमें 'उत्कृष्ट' शब्द का विपरीतार्थक शब्द है –",
      oen: ["Nikrisht (inferior)", "Adham (lowly)", "Neech (base)"],
      ohi: ["निकृष्ट", "अधम", "नीच"],
      c: 3,
      xen: "All three (nikrisht, adham, neech) convey the opposite sense of 'utkrisht', so 'More than one of the above'.",
      xhi: "निकृष्ट, अधम और नीच तीनों 'उत्कृष्ट' के विपरीत भाव देते हैं, इसलिए 'उपर्युक्त में से एक से अधिक'।" }),

    Q({ id: "tre3_chem_h27", subject: HI, topic: "वाक्य शुद्धि", d: "Moderate",
      qen: "H-27. Among these, the correct sentence is –",
      qhi: "H-27. इनमें शुद्ध वाक्य है –",
      oen: ["किसी भी आदमी को भेज दो (Send any man)", "हम तो अवश्य जायेंगे (We will certainly go)", "यह कविता अनेक भाव प्रकट करती है (This poem expresses many emotions)"],
      ohi: ["किसी भी आदमी को भेज दो", "हम तो अवश्य जायेंगे", "यह कविता अनेक भाव प्रकट करती है"],
      c: 3,
      xen: "All three sentences are grammatically acceptable, so 'More than one of the above'. (Verify with the official answer key.)",
      xhi: "तीनों वाक्य व्याकरण की दृष्टि से स्वीकार्य हैं, इसलिए 'उपर्युक्त में से एक से अधिक'। (आधिकारिक उत्तर-कुंजी से मिलान कर लें।)" }),

    Q({ id: "tre3_chem_h28", subject: HI, topic: "पर्यायवाची शब्द",
      qen: "H-28. Among these, the synonym of 'Jal' (water) is –",
      qhi: "H-28. इनमें 'जल' शब्द का पर्यायवाची शब्द है –",
      oen: ["Jeevan (life)", "Amrit (nectar)", "Paani (water)"],
      ohi: ["जीवन", "अमृत", "पानी"],
      c: 3,
      xen: "Jeevan, amrit and paani are all recognised synonyms of 'jal', so 'More than one of the above'.",
      xhi: "जीवन, अमृत और पानी तीनों 'जल' के पर्यायवाची हैं, इसलिए 'उपर्युक्त में से एक से अधिक'।" }),

    Q({ id: "tre3_chem_h29", subject: HI, topic: "अनेक शब्दों के लिए एक शब्द",
      qen: "H-29. One word for the phrase 'where people meet' is –",
      qhi: "H-29. 'जहाँ लोगों का मिलन हो' वाक्यखण्ड के लिए एक शब्द है –",
      oen: ["Mela (fair)", "Sammelan (conference)", "Mel (union/harmony)"],
      ohi: ["मेला", "सम्मेलन", "मेल"],
      c: 0,
      xen: "A place where many people gather and meet is a 'Mela'.",
      xhi: "जहाँ बहुत-से लोगों का मिलन होता है, उसे 'मेला' कहते हैं।" }),

    Q({ id: "tre3_chem_h30", subject: HI, topic: "मुहावरे",
      qen: "H-30. The meaning of the idiom 'खटाई में पड़ना' is –",
      qhi: "H-30. 'खटाई में पड़ना' मुहावरे का अर्थ है –",
      oen: ["Falling into a mess", "Getting peace/rest", "Facing an obstacle"],
      ohi: ["झमेले में पड़ना", "चैन मिलना", "विघ्न आना"],
      c: 2,
      xen: "'Khatai mein padna' means a task getting stuck/delayed because of an obstacle (vighn aana).",
      xhi: "'खटाई में पड़ना' का अर्थ है किसी काम में बाधा आने से उसका अटक जाना/टल जाना, यानी विघ्न आना।" })
  ];

  // ---------- Merge into the master bank (no duplicates on reload) ----------
  window.MASTER_QUESTIONS = window.MASTER_QUESTIONS || [];
  var existing = {};
  window.MASTER_QUESTIONS.forEach(function (x) { existing[x.id] = true; });
  LANG_QUESTIONS.forEach(function (x) {
    if (!existing[x.id]) window.MASTER_QUESTIONS.push(x);
  });
})();
