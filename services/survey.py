"""
Uye memnuniyet anketi.

Her uyeye kendi dilinde (son giriste tarayicinin dili; bilinmiyorsa
Ingilizce) kisisel bir e-posta gider. E-postadaki link uyeye ozel ve
imzali: giris yapmadan formu acar, cevap uye basina bir kez saklanir
(tekrar gonderirse guncellenir).

Gonderimi yonetici /admin/survey'deki tusla baslatir: o gunun kotasi
hemen gider (Resend ucretsiz plani gunde 100; sifre sifirlama ve davetlere
pay birakilir). Uye sayisi kotayi asarsa kalanlar sonraki gunlerde
otomatik gider; herkes alinca durur. Yonetici duraklatabilir, test
gonderebilir ve sonuclari gorur.
"""
import hashlib
import hmac
import html
import threading
import time
from datetime import datetime, timezone

import config
from services import mailer, outreach
from services.database import db

LANGS = ("en", "tr", "es", "de", "fr", "pt", "it")
LANG_NAMES = {"en": "English", "tr": "Türkçe", "es": "Español", "de": "Deutsch",
              "fr": "Français", "pt": "Português", "it": "Italiano"}
SEND_HOUR_UTC = 15
# Gunluk Resend kotasindan sifre sifirlama/uyarilar icin pay
DAILY_CAP = max(0, config.OUTREACH_DAILY_LIMIT - 10)

FREQ = ("daily", "weekly_few", "weekly", "rarely", "first")
FEATURES = ("scores", "predictions", "waiver", "rankings", "trade", "games", "auction", "league", "watchlist")
WANT = ("sync", "proj", "alerts", "app", "games", "friends", "dynasty", "news")


def pick_lang(accept_language):
    """Accept-Language basligindan desteklenen ilk dil (agirlik sirasiyla)."""
    tags = []
    for i, part in enumerate((accept_language or "").split(",")):
        bits = part.strip().split(";")
        tag = bits[0].strip().lower()
        if not tag or tag == "*":
            continue
        q = 1.0
        for b in bits[1:]:
            b = b.strip()
            if b.startswith("q="):
                try:
                    q = float(b[2:])
                except ValueError:
                    q = 0.0
        tags.append((-q, i, tag.split("-")[0]))
    for _, _, base in sorted(tags):
        if base in LANGS:
            return base
    return None


def token(user_id):
    return hmac.new(config.SECRET_KEY.encode(), f"survey:{int(user_id)}".encode(),
                    hashlib.sha256).hexdigest()[:24]


def verify(user_id, tok):
    try:
        return hmac.compare_digest(token(int(user_id)), tok or "")
    except (TypeError, ValueError):
        return False


def link(user_id, lang):
    return f"{config.SITE_URL.rstrip('/')}/survey?u={int(user_id)}&t={token(user_id)}&l={lang}"


# ==================== METINLER ====================

T = {
    "en": {
        "subject": "Two minutes to help shape HoopLife?",
        "hi": "Hi {name},",
        "body": ("You signed up for HoopLife NBA, and I'd like to know how it's going for you.\n\n"
                 "I'm Teoman, and I build the site on my own. Your answers decide what I fix and build next. "
                 "The form has 6 short questions and takes about two minutes:"),
        "cta": "Open the survey",
        "sign": "Thanks,\nTeoman\nHoopLife NBA",
        "footer": "You're getting this because you have a HoopLife NBA account. Don't want emails from us? ",
        "unsub": "Unsubscribe",
        "title": "How is HoopLife working for you?",
        "intro": "6 short questions, about two minutes. Only the last two are written answers, and both are optional.",
        "q_freq": "How often do you use HoopLife?",
        "freq": {"daily": "Every day", "weekly_few": "A few times a week", "weekly": "About once a week",
                 "rarely": "Less than once a week", "first": "I've barely used it"},
        "q_sat": "Overall, how happy are you with the site?",
        "sat_lo": "Not happy", "sat_hi": "Very happy",
        "q_nps": "How likely are you to recommend HoopLife to a friend?",
        "nps_lo": "Not likely", "nps_hi": "Very likely",
        "q_feat": "Which parts do you use? Pick all that apply.",
        "feat": {"scores": "Scores and box scores", "predictions": "Game predictions", "waiver": "Waiver wire",
                 "rankings": "Rankings", "trade": "Trade analyzer", "games": "Daily games (mystery player, grid...)",
                 "auction": "Auction and games with friends", "league": "My League (ESPN)", "watchlist": "Watchlist"},
        "q_want": 'What would you like to see on HoopLife next? Pick all that apply.',
        "want": {"sync": 'Yahoo and Sleeper league support', "proj": 'Player projections and start/sit advice', "alerts": 'Injury and lineup alerts', "app": 'A mobile app', "games": 'More daily games', "friends": 'More games to play with friends', "dynasty": 'Dynasty and keeper tools', "news": 'News and rumors in one place'},
        "q_like": "What do you like most? (optional)",
        "q_sug": "What should I fix, change or add? (optional)",
        "submit": "Send answers",
        "need": "Please answer the first three questions.",
        "thanks_t": "Thank you!",
        "thanks": "Your answers are saved. I read every one of them. You can change them any time from the same link.",
        "back": "Back to HoopLife",
        "bad_t": "This link doesn't work",
        "bad": "It may have been cut off. Sign in and open this page again, or reply to the email.",
        "edit_note": "You already answered. You can change your answers below.",
    },
    "tr": {
        "subject": "HoopLife'ı birlikte geliştirelim mi? 2 dakikanı alır",
        "hi": "Merhaba {name},",
        "body": ("HoopLife NBA'e üye oldun; sitenin senin için nasıl gittiğini merak ediyorum.\n\n"
                 "Ben Teoman, siteyi tek başıma geliştiriyorum. Neyi düzelteceğime ve ne ekleyeceğime senin cevapların karar verecek. "
                 "Form 6 kısa sorudan oluşuyor, yaklaşık iki dakika sürüyor:"),
        "cta": "Ankete git",
        "sign": "Teşekkürler,\nTeoman\nHoopLife NBA",
        "footer": "Bu e-postayı HoopLife NBA hesabın olduğu için aldın. Bizden e-posta almak istemiyorsan: ",
        "unsub": "Abonelikten çık",
        "title": "HoopLife senin için nasıl gidiyor?",
        "intro": "6 kısa soru, yaklaşık iki dakika. Yalnızca son ikisi yazılı ve ikisi de isteğe bağlı.",
        "q_freq": "HoopLife'ı ne sıklıkla kullanıyorsun?",
        "freq": {"daily": "Her gün", "weekly_few": "Haftada birkaç kez", "weekly": "Haftada bir civarı",
                 "rarely": "Haftada birden az", "first": "Neredeyse hiç kullanmadım"},
        "q_sat": "Genel olarak siteden ne kadar memnunsun?",
        "sat_lo": "Memnun değilim", "sat_hi": "Çok memnunum",
        "q_nps": "HoopLife'ı bir arkadaşına önerme ihtimalin nedir?",
        "nps_lo": "Düşük", "nps_hi": "Çok yüksek",
        "q_feat": "Hangi bölümleri kullanıyorsun? Uyanların hepsini seç.",
        "feat": {"scores": "Skorlar ve maç istatistikleri", "predictions": "Maç tahminleri", "waiver": "Waiver wire",
                 "rankings": "Sıralamalar", "trade": "Takas analizi", "games": "Günlük oyunlar (gizemli oyuncu, grid...)",
                 "auction": "Açık artırma ve arkadaşlarla oyunlar", "league": "Ligim (ESPN)", "watchlist": "Takip listesi"},
        "q_want": "HoopLife'ta bundan sonra ne görmek isterdin? Uyanların hepsini seç.",
        "want": {"sync": 'Yahoo ve Sleeper lig desteği', "proj": 'Oyuncu projeksiyonları ve kimi oynatmalı önerileri', "alerts": 'Sakatlık ve kadro uyarıları', "app": 'Mobil uygulama', "games": 'Daha fazla günlük oyun', "friends": 'Arkadaşlarla oynanacak daha fazla oyun', "dynasty": 'Dynasty ve keeper araçları', "news": 'Haberler ve söylentiler tek yerde'},
        "q_like": "En çok neyi seviyorsun? (isteğe bağlı)",
        "q_sug": "Neyi düzelteyim, değiştireyim ya da ekleyeyim? (isteğe bağlı)",
        "submit": "Cevapları gönder",
        "need": "Lütfen ilk üç soruyu cevapla.",
        "thanks_t": "Teşekkürler!",
        "thanks": "Cevapların kaydedildi, hepsini tek tek okuyorum. Aynı linkten istediğin zaman değiştirebilirsin.",
        "back": "HoopLife'a dön",
        "bad_t": "Bu link çalışmıyor",
        "bad": "Link kesilmiş olabilir. Giriş yapıp bu sayfayı yeniden aç ya da e-postayı yanıtla.",
        "edit_note": "Bu anketi daha önce cevaplamışsın. Cevaplarını aşağıdan değiştirebilirsin.",
    },
    "es": {
        "subject": "¿Dos minutos para ayudar a mejorar HoopLife?",
        "hi": "Hola {name}:",
        "body": ("Te registraste en HoopLife NBA y me gustaría saber qué tal te va.\n\n"
                 "Soy Teoman y desarrollo la web yo solo. Tus respuestas deciden qué arreglo y qué construyo a continuación. "
                 "Son 6 preguntas cortas, unos dos minutos:"),
        "cta": "Abrir la encuesta",
        "sign": "Gracias,\nTeoman\nHoopLife NBA",
        "footer": "Recibes este correo porque tienes una cuenta en HoopLife NBA. ¿No quieres más correos? ",
        "unsub": "Darte de baja",
        "title": "¿Qué tal te funciona HoopLife?",
        "intro": "6 preguntas cortas, unos dos minutos. Solo las dos últimas son de texto y ambas son opcionales.",
        "q_freq": "¿Con qué frecuencia usas HoopLife?",
        "freq": {"daily": "Todos los días", "weekly_few": "Varias veces por semana", "weekly": "Una vez por semana",
                 "rarely": "Menos de una vez por semana", "first": "Casi no lo he usado"},
        "q_sat": "En general, ¿qué tan satisfecho estás con la web?",
        "sat_lo": "Nada satisfecho", "sat_hi": "Muy satisfecho",
        "q_nps": "¿Qué probabilidad hay de que recomiendes HoopLife a un amigo?",
        "nps_lo": "Poco probable", "nps_hi": "Muy probable",
        "q_feat": "¿Qué partes usas? Marca todas las que correspondan.",
        "feat": {"scores": "Resultados y estadísticas", "predictions": "Predicciones de partidos", "waiver": "Waiver wire",
                 "rankings": "Rankings", "trade": "Analizador de traspasos", "games": "Juegos diarios (jugador misterioso, grid...)",
                 "auction": "Subasta y juegos con amigos", "league": "Mi liga (ESPN)", "watchlist": "Lista de seguimiento"},
        "q_want": '¿Qué te gustaría ver en HoopLife a continuación? Marca todas las que correspondan.',
        "want": {"sync": 'Soporte para ligas de Yahoo y Sleeper', "proj": 'Proyecciones de jugadores y consejos de alineación', "alerts": 'Alertas de lesiones y alineaciones', "app": 'Una app móvil', "games": 'Más juegos diarios', "friends": 'Más juegos para jugar con amigos', "dynasty": 'Herramientas para ligas dynasty y keeper', "news": 'Noticias y rumores en un solo lugar'},
        "q_like": "¿Qué es lo que más te gusta? (opcional)",
        "q_sug": "¿Qué debería arreglar, cambiar o añadir? (opcional)",
        "submit": "Enviar respuestas",
        "need": "Responde las tres primeras preguntas, por favor.",
        "thanks_t": "¡Gracias!",
        "thanks": "Tus respuestas se han guardado. Las leo todas. Puedes cambiarlas cuando quieras desde el mismo enlace.",
        "back": "Volver a HoopLife",
        "bad_t": "Este enlace no funciona",
        "bad": "Puede que esté cortado. Inicia sesión y vuelve a abrir esta página, o responde al correo.",
        "edit_note": "Ya respondiste. Puedes cambiar tus respuestas abajo.",
    },
    "de": {
        "subject": "Zwei Minuten, um HoopLife besser zu machen?",
        "hi": "Hallo {name},",
        "body": ("du hast dich bei HoopLife NBA angemeldet, und ich möchte wissen, wie es dir damit geht.\n\n"
                 "Ich bin Teoman und entwickle die Seite allein. Deine Antworten entscheiden, was ich als Nächstes verbessere und baue. "
                 "Es sind 6 kurze Fragen, etwa zwei Minuten:"),
        "cta": "Zur Umfrage",
        "sign": "Danke,\nTeoman\nHoopLife NBA",
        "footer": "Du bekommst diese E-Mail, weil du ein Konto bei HoopLife NBA hast. Keine E-Mails mehr? ",
        "unsub": "Abmelden",
        "title": "Wie gefällt dir HoopLife?",
        "intro": "6 kurze Fragen, etwa zwei Minuten. Nur die letzten beiden sind Textantworten, und beide sind freiwillig.",
        "q_freq": "Wie oft nutzt du HoopLife?",
        "freq": {"daily": "Jeden Tag", "weekly_few": "Mehrmals pro Woche", "weekly": "Etwa einmal pro Woche",
                 "rarely": "Seltener als einmal pro Woche", "first": "Kaum genutzt"},
        "q_sat": "Wie zufrieden bist du insgesamt mit der Seite?",
        "sat_lo": "Unzufrieden", "sat_hi": "Sehr zufrieden",
        "q_nps": "Wie wahrscheinlich ist es, dass du HoopLife einem Freund empfiehlst?",
        "nps_lo": "Unwahrscheinlich", "nps_hi": "Sehr wahrscheinlich",
        "q_feat": "Welche Bereiche nutzt du? Wähle alle passenden aus.",
        "feat": {"scores": "Ergebnisse und Boxscores", "predictions": "Spielprognosen", "waiver": "Waiver Wire",
                 "rankings": "Rankings", "trade": "Trade-Analyse", "games": "Tägliche Spiele (Mystery Player, Grid...)",
                 "auction": "Auktion und Spiele mit Freunden", "league": "Meine Liga (ESPN)", "watchlist": "Watchlist"},
        "q_want": 'Was würdest du als Nächstes gern auf HoopLife sehen? Wähle alle passenden aus.',
        "want": {"sync": 'Unterstützung für Yahoo- und Sleeper-Ligen', "proj": 'Spielerprognosen und Start/Sit-Tipps', "alerts": 'Verletzungs- und Aufstellungs-Alarme', "app": 'Eine mobile App', "games": 'Mehr tägliche Spiele', "friends": 'Mehr Spiele mit Freunden', "dynasty": 'Tools für Dynasty- und Keeper-Ligen', "news": 'News und Gerüchte an einem Ort'},
        "q_like": "Was gefällt dir am besten? (optional)",
        "q_sug": "Was soll ich verbessern, ändern oder hinzufügen? (optional)",
        "submit": "Antworten senden",
        "need": "Bitte beantworte die ersten drei Fragen.",
        "thanks_t": "Danke!",
        "thanks": "Deine Antworten sind gespeichert. Ich lese jede einzelne. Über denselben Link kannst du sie jederzeit ändern.",
        "back": "Zurück zu HoopLife",
        "bad_t": "Dieser Link funktioniert nicht",
        "bad": "Er wurde vielleicht abgeschnitten. Melde dich an und öffne diese Seite erneut, oder antworte auf die E-Mail.",
        "edit_note": "Du hast schon geantwortet. Unten kannst du deine Antworten ändern.",
    },
    "fr": {
        "subject": "Deux minutes pour améliorer HoopLife ?",
        "hi": "Bonjour {name},",
        "body": ("Tu t'es inscrit sur HoopLife NBA et j'aimerais savoir comment ça se passe pour toi.\n\n"
                 "Je suis Teoman et je développe le site seul. Tes réponses décident de ce que je corrige et construis ensuite. "
                 "Il y a 6 questions courtes, environ deux minutes :"),
        "cta": "Ouvrir le questionnaire",
        "sign": "Merci,\nTeoman\nHoopLife NBA",
        "footer": "Tu reçois cet e-mail car tu as un compte HoopLife NBA. Tu ne veux plus d'e-mails ? ",
        "unsub": "Se désabonner",
        "title": "Comment se passe HoopLife pour toi ?",
        "intro": "6 questions courtes, environ deux minutes. Seules les deux dernières demandent du texte, et elles sont facultatives.",
        "q_freq": "À quelle fréquence utilises-tu HoopLife ?",
        "freq": {"daily": "Tous les jours", "weekly_few": "Plusieurs fois par semaine", "weekly": "Environ une fois par semaine",
                 "rarely": "Moins d'une fois par semaine", "first": "Je l'ai à peine utilisé"},
        "q_sat": "Globalement, es-tu satisfait du site ?",
        "sat_lo": "Pas satisfait", "sat_hi": "Très satisfait",
        "q_nps": "Quelle est la probabilité que tu recommandes HoopLife à un ami ?",
        "nps_lo": "Peu probable", "nps_hi": "Très probable",
        "q_feat": "Quelles parties utilises-tu ? Coche tout ce qui s'applique.",
        "feat": {"scores": "Scores et box scores", "predictions": "Pronostics de matchs", "waiver": "Waiver wire",
                 "rankings": "Classements", "trade": "Analyse d'échanges", "games": "Jeux quotidiens (joueur mystère, grid...)",
                 "auction": "Enchères et jeux entre amis", "league": "Ma ligue (ESPN)", "watchlist": "Liste de suivi"},
        "q_want": "Qu'aimerais-tu voir ensuite sur HoopLife ? Coche tout ce qui s'applique.",
        "want": {"sync": 'Prise en charge des ligues Yahoo et Sleeper', "proj": 'Projections des joueurs et conseils de titularisation', "alerts": 'Alertes blessures et compositions', "app": 'Une application mobile', "games": 'Plus de jeux quotidiens', "friends": 'Plus de jeux entre amis', "dynasty": 'Outils pour ligues dynasty et keeper', "news": 'Actus et rumeurs au même endroit'},
        "q_like": "Qu'est-ce que tu préfères ? (facultatif)",
        "q_sug": "Que devrais-je corriger, changer ou ajouter ? (facultatif)",
        "submit": "Envoyer mes réponses",
        "need": "Merci de répondre aux trois premières questions.",
        "thanks_t": "Merci !",
        "thanks": "Tes réponses sont enregistrées. Je les lis toutes. Tu peux les modifier à tout moment avec le même lien.",
        "back": "Retour sur HoopLife",
        "bad_t": "Ce lien ne fonctionne pas",
        "bad": "Il a peut-être été coupé. Connecte-toi et rouvre cette page, ou réponds à l'e-mail.",
        "edit_note": "Tu as déjà répondu. Tu peux modifier tes réponses ci-dessous.",
    },
    "pt": {
        "subject": "Dois minutos para ajudar a melhorar o HoopLife?",
        "hi": "Olá {name},",
        "body": ("Você se cadastrou no HoopLife NBA e eu queria saber como está sendo para você.\n\n"
                 "Sou o Teoman e desenvolvo o site sozinho. Suas respostas decidem o que eu corrijo e construo a seguir. "
                 "São 6 perguntas curtas, uns dois minutos:"),
        "cta": "Abrir a pesquisa",
        "sign": "Obrigado,\nTeoman\nHoopLife NBA",
        "footer": "Você recebeu este e-mail porque tem uma conta no HoopLife NBA. Não quer mais e-mails? ",
        "unsub": "Cancelar inscrição",
        "title": "Como o HoopLife está sendo para você?",
        "intro": "6 perguntas curtas, uns dois minutos. Só as duas últimas são de texto, e ambas são opcionais.",
        "q_freq": "Com que frequência você usa o HoopLife?",
        "freq": {"daily": "Todos os dias", "weekly_few": "Algumas vezes por semana", "weekly": "Cerca de uma vez por semana",
                 "rarely": "Menos de uma vez por semana", "first": "Quase não usei"},
        "q_sat": "No geral, quão satisfeito você está com o site?",
        "sat_lo": "Insatisfeito", "sat_hi": "Muito satisfeito",
        "q_nps": "Qual a chance de você recomendar o HoopLife a um amigo?",
        "nps_lo": "Pouco provável", "nps_hi": "Muito provável",
        "q_feat": "Quais partes você usa? Marque todas que se aplicam.",
        "feat": {"scores": "Placares e box scores", "predictions": "Previsões de jogos", "waiver": "Waiver wire",
                 "rankings": "Rankings", "trade": "Analisador de trocas", "games": "Jogos diários (jogador misterioso, grid...)",
                 "auction": "Leilão e jogos com amigos", "league": "Minha liga (ESPN)", "watchlist": "Lista de observação"},
        "q_want": 'O que você gostaria de ver no HoopLife a seguir? Marque todas que se aplicam.',
        "want": {"sync": 'Suporte a ligas do Yahoo e Sleeper', "proj": 'Projeções de jogadores e dicas de escalação', "alerts": 'Alertas de lesões e escalações', "app": 'Um app para celular', "games": 'Mais jogos diários', "friends": 'Mais jogos para jogar com amigos', "dynasty": 'Ferramentas para ligas dynasty e keeper', "news": 'Notícias e rumores em um só lugar'},
        "q_like": "Do que você mais gosta? (opcional)",
        "q_sug": "O que devo corrigir, mudar ou adicionar? (opcional)",
        "submit": "Enviar respostas",
        "need": "Responda às três primeiras perguntas, por favor.",
        "thanks_t": "Obrigado!",
        "thanks": "Suas respostas foram salvas. Eu leio todas. Você pode alterá-las quando quiser pelo mesmo link.",
        "back": "Voltar ao HoopLife",
        "bad_t": "Este link não funciona",
        "bad": "Ele pode ter sido cortado. Entre na sua conta e abra esta página de novo, ou responda ao e-mail.",
        "edit_note": "Você já respondeu. Pode alterar suas respostas abaixo.",
    },
    "it": {
        "subject": "Due minuti per migliorare HoopLife?",
        "hi": "Ciao {name},",
        "body": ("Ti sei iscritto a HoopLife NBA e mi piacerebbe sapere come ti trovi.\n\n"
                 "Sono Teoman e sviluppo il sito da solo. Le tue risposte decidono cosa sistemo e cosa costruisco dopo. "
                 "Sono 6 domande brevi, circa due minuti:"),
        "cta": "Apri il sondaggio",
        "sign": "Grazie,\nTeoman\nHoopLife NBA",
        "footer": "Ricevi questa e-mail perché hai un account HoopLife NBA. Non vuoi più e-mail? ",
        "unsub": "Annulla l'iscrizione",
        "title": "Come ti trovi con HoopLife?",
        "intro": "6 domande brevi, circa due minuti. Solo le ultime due sono a testo libero, ed entrambe sono facoltative.",
        "q_freq": "Quanto spesso usi HoopLife?",
        "freq": {"daily": "Ogni giorno", "weekly_few": "Qualche volta a settimana", "weekly": "Circa una volta a settimana",
                 "rarely": "Meno di una volta a settimana", "first": "L'ho usato pochissimo"},
        "q_sat": "Nel complesso, quanto sei soddisfatto del sito?",
        "sat_lo": "Per niente", "sat_hi": "Molto soddisfatto",
        "q_nps": "Quanto è probabile che consigli HoopLife a un amico?",
        "nps_lo": "Poco probabile", "nps_hi": "Molto probabile",
        "q_feat": "Quali parti usi? Seleziona tutte quelle che usi.",
        "feat": {"scores": "Risultati e box score", "predictions": "Pronostici delle partite", "waiver": "Waiver wire",
                 "rankings": "Classifiche", "trade": "Analisi degli scambi", "games": "Giochi quotidiani (giocatore misterioso, grid...)",
                 "auction": "Asta e giochi con amici", "league": "La mia lega (ESPN)", "watchlist": "Lista osservati"},
        "q_want": 'Cosa ti piacerebbe vedere su HoopLife in futuro? Seleziona tutte quelle che vuoi.',
        "want": {"sync": 'Supporto per leghe Yahoo e Sleeper', "proj": 'Proiezioni dei giocatori e consigli su chi schierare', "alerts": 'Avvisi su infortuni e formazioni', "app": "Un'app per smartphone", "games": 'Più giochi quotidiani', "friends": 'Più giochi da fare con gli amici', "dynasty": 'Strumenti per leghe dynasty e keeper', "news": 'Notizie e rumor in un unico posto'},
        "q_like": "Cosa ti piace di più? (facoltativo)",
        "q_sug": "Cosa dovrei sistemare, cambiare o aggiungere? (facoltativo)",
        "submit": "Invia le risposte",
        "need": "Rispondi alle prime tre domande, per favore.",
        "thanks_t": "Grazie!",
        "thanks": "Le tue risposte sono salvate. Le leggo tutte. Puoi modificarle quando vuoi dallo stesso link.",
        "back": "Torna a HoopLife",
        "bad_t": "Questo link non funziona",
        "bad": "Potrebbe essere stato tagliato. Accedi e riapri questa pagina, oppure rispondi all'e-mail.",
        "edit_note": "Hai già risposto. Puoi modificare le tue risposte qui sotto.",
    },
}


def texts(lang):
    return T.get(lang if lang in T else "en")


# Tek hatirlatma: kisa, kisisel; formun yaninda tek cumlelik cevap da yeter
REMIND_FROM = datetime(2027, 1, 5, tzinfo=timezone.utc)   # tatil donemi bitince
R = {
    "en": {"subject": "One quick question about HoopLife",
           "body": ("A few weeks ago I sent you a short survey about HoopLife. I see you've been back on the site, "
                    "so your answers would help me a lot.\n\n"
                    "If you don't have two minutes, just reply to this email with one sentence: "
                    "what is the one thing I should fix or add first?"),
           "or": "Or open the form:"},
    "tr": {"subject": "HoopLife hakkında tek bir soru",
           "body": ("Birkaç hafta önce sana HoopLife hakkında kısa bir anket göndermiştim. Siteye tekrar uğradığını görüyorum, "
                    "o yüzden fikrin bana çok yardımcı olur.\n\n"
                    "İki dakikan yoksa bu e-postaya tek cümleyle cevap vermen yeter: "
                    "önce neyi düzeltmemi ya da eklememi istersin?"),
           "or": "Ya da formu aç:"},
    "es": {"subject": "Una pregunta rápida sobre HoopLife",
           "body": ("Hace unas semanas te envié una encuesta corta sobre HoopLife. Veo que has vuelto al sitio, "
                    "así que tu opinión me ayudaría mucho.\n\n"
                    "Si no tienes dos minutos, responde a este correo con una frase: "
                    "¿qué es lo primero que debería arreglar o añadir?"),
           "or": "O abre el formulario:"},
    "de": {"subject": "Eine kurze Frage zu HoopLife",
           "body": ("Vor ein paar Wochen habe ich dir eine kurze Umfrage zu HoopLife geschickt. Ich sehe, dass du wieder "
                    "auf der Seite warst, deshalb würde mir deine Meinung sehr helfen.\n\n"
                    "Wenn du keine zwei Minuten hast, antworte einfach mit einem Satz auf diese E-Mail: "
                    "Was sollte ich als Erstes verbessern oder hinzufügen?"),
           "or": "Oder öffne das Formular:"},
    "fr": {"subject": "Une petite question sur HoopLife",
           "body": ("Il y a quelques semaines, je t'ai envoyé un court sondage sur HoopLife. Je vois que tu es revenu sur le site, "
                    "alors ton avis m'aiderait beaucoup.\n\n"
                    "Si tu n'as pas deux minutes, réponds simplement à cet e-mail en une phrase : "
                    "quelle est la première chose que je devrais corriger ou ajouter ?"),
           "or": "Ou ouvre le formulaire :"},
    "pt": {"subject": "Uma pergunta rápida sobre o HoopLife",
           "body": ("Há algumas semanas te enviei uma pesquisa curta sobre o HoopLife. Vi que você voltou ao site, "
                    "então sua opinião me ajudaria muito.\n\n"
                    "Se não tiver dois minutos, é só responder a este e-mail com uma frase: "
                    "qual é a primeira coisa que eu deveria corrigir ou adicionar?"),
           "or": "Ou abra o formulário:"},
    "it": {"subject": "Una domanda veloce su HoopLife",
           "body": ("Qualche settimana fa ti ho inviato un breve sondaggio su HoopLife. Vedo che sei tornato sul sito, "
                    "quindi la tua opinione mi aiuterebbe molto.\n\n"
                    "Se non hai due minuti, rispondi a questa e-mail con una frase: "
                    "qual è la prima cosa che dovrei sistemare o aggiungere?"),
           "or": "Oppure apri il modulo:"},
}


# ==================== E-POSTA ====================

def render_email(user, lang, remind=False):
    """Bir uyeye gidecek konu, duz metin ve HTML (remind: tek hatirlatma)."""
    t = dict(texts(lang))
    if remind:
        r = R.get(lang if lang in R else "en")
        t.update(subject=r["subject"], body=r["body"] + "\n\n" + r["or"], cta=t["cta"])
    url = link(user["id"], lang)
    unsub = outreach.unsubscribe_url(user["email"])
    name = (user.get("username") or "").strip()
    hi = t["hi"].format(name=name)
    text = (f"{hi}\n\n{t['body']}\n\n{url}\n\n{t['sign']}\n\n--\n{t['footer']}{unsub}")
    esc = html.escape
    paras = "".join(f'<p style="margin:0 0 14px">{esc(p).replace(chr(10), "<br>")}</p>'
                    for p in [hi] + t["body"].split("\n\n"))
    body = (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.55;color:#1a1a1a;max-width:560px">'
        + paras
        + f'<p style="margin:4px 0 22px"><a href="{esc(url)}" style="display:inline-block;background:#1d4ed8;color:#ffffff;'
          f'text-decoration:none;padding:11px 20px;border-radius:8px;font-weight:bold">{esc(t["cta"])}</a></p>'
        + f'<p style="margin:0 0 14px">{esc(t["sign"]).replace(chr(10), "<br>")}</p>'
        + f'<p style="margin:24px 0 0;font-size:12px;color:#777">{esc(t["footer"])}'
          f'<a href="{esc(unsub)}" style="color:#777">{esc(t["unsub"])}</a>.</p></div>')
    return {"subject": t["subject"], "text": text, "html": body, "unsubscribe": unsub}


def message(user, lang, remind=False):
    r = render_email(user, lang, remind)
    return {
        "from": config.OUTREACH_FROM,
        "to": [user["email"]],
        "reply_to": config.OUTREACH_REPLY_TO,
        "subject": r["subject"],
        "html": r["html"],
        "text": r["text"],
        "headers": {
            "List-Unsubscribe": f"<{r['unsubscribe']}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    }


# ==================== GONDERIM ====================

_lock = threading.Lock()


def quota_left():
    used = db.outreach_sent_today() + db.survey_sent_today()
    return max(0, DAILY_CAP - used)


def send_batch(limit=None):
    """Kalan gunluk kota kadar uyeye gonderir. Gonderilen sayi doner."""
    if not (mailer.enabled() and db.available):
        return 0
    with _lock:
        n = quota_left() if limit is None else min(limit, quota_left())
        if n <= 0:
            return 0
        targets = db.survey_targets(n)
        sent = 0
        for i in range(0, len(targets), 100):
            chunk = targets[i:i + 100]
            langs = [u.get("lang") if u.get("lang") in LANGS else "en" for u in chunk]
            ok, err = mailer.send_batch([message(u, lg) for u, lg in zip(chunk, langs)])
            for u, lg in zip(chunk, langs):
                db.survey_record_send(u["id"], u["email"], lg, ok, err)
            if not ok:
                print(f"survey: batch failed: {err}")
                break
            sent += len(chunk)
        print(f"survey: sent {sent}")
        return sent


def send_reminders(now=None):
    """Hatirlatmalar (REMIND_FROM'dan sonra, uye basina bir kez). Ilk gonderimlerden sonra kalan kota."""
    now = now or datetime.now(timezone.utc)
    if now < REMIND_FROM or not (mailer.enabled() and db.available):
        return 0
    with _lock:
        n = quota_left()
        if n <= 0:
            return 0
        targets = db.survey_remind_targets(n)
        if not targets:
            return 0
        langs = [u.get("lang") if u.get("lang") in LANGS else "en" for u in targets]
        ok, err = mailer.send_batch([message(u, lg, remind=True) for u, lg in zip(targets, langs)])
        if not ok:
            print(f"survey: reminders failed: {err}")
            return 0
        for u in targets:
            db.survey_mark_reminded(u["id"])
        print(f"survey: reminded {len(targets)}")
        return len(targets)


def active():
    """Yonetici gonderimi baslatti mi (ve duraklatmadi mi)?"""
    return db.setting("survey_active") == "1" and db.setting("survey_paused") != "1"


def launch():
    """Tus: gonderimi baslatir ve bugunun kotasini hemen gonderir."""
    db.set_setting("survey_active", "1")
    db.set_setting("survey_paused", "0")
    return send_batch()


def _loop():
    time.sleep(300)
    while True:
        try:
            # Kota gece yarisi (UTC) yenilenir; kalanlar ertesi gun gider.
            if active() and datetime.now(timezone.utc).hour >= SEND_HOUR_UTC:
                send_batch()
                send_reminders()
        except Exception as exc:
            print(f"survey loop failed: {exc}")
        time.sleep(1800)


def start():
    if not (mailer.enabled() and db.available):
        return
    threading.Thread(target=_loop, daemon=True, name="survey").start()


# ==================== CEVAPLAR ====================

def clean_answers(form):
    """Formdan gelen cevaplari dogrular. (veri, eksik_mi) doner."""
    def one(key, allowed):
        v = (form.get(key) or "").strip()
        return v if v in allowed else None

    def num(key, lo, hi):
        try:
            v = int(form.get(key))
        except (TypeError, ValueError):
            return None
        return v if lo <= v <= hi else None

    data = {
        "freq": one("freq", FREQ),
        "sat": num("sat", 1, 5),
        "nps": num("nps", 0, 10),
        "features": [f for f in form.getlist("features") if f in FEATURES] if hasattr(form, "getlist") else [],
        "want": [w for w in form.getlist("want") if w in WANT] if hasattr(form, "getlist") else [],
        "likes": (form.get("likes") or "").strip()[:2000],
        "suggest": (form.get("suggest") or "").strip()[:4000],
    }
    missing = data["freq"] is None or data["sat"] is None or data["nps"] is None
    return data, missing


def summary(rows):
    """Yonetici sayfasi icin ozet."""
    n = len(rows)
    out = {"n": n}
    if not n:
        return out
    sats = [r["sat"] for r in rows if r.get("sat")]
    npss = [r["nps"] for r in rows if r.get("nps") is not None]
    out["sat"] = round(sum(sats) / len(sats), 2) if sats else None
    if npss:
        pro = sum(1 for v in npss if v >= 9)
        det = sum(1 for v in npss if v <= 6)
        out["nps"] = round(100 * (pro - det) / len(npss))
        out["nps_avg"] = round(sum(npss) / len(npss), 1)

    def dist(key, keys):
        c = {k: 0 for k in keys}
        for r in rows:
            v = r.get(key)
            if v in c:
                c[v] += 1
        return [(k, c[k], round(100 * c[k] / n)) for k in keys]

    out["freq"] = dist("freq", FREQ)

    def multi(key, keys):
        c = {k: 0 for k in keys}
        for r in rows:
            for f in (r.get(key) or "").split(","):
                if f in c:
                    c[f] += 1
        return sorted(((k, v, round(100 * v / n)) for k, v in c.items()), key=lambda x: -x[1])
    out["features"] = multi("features", FEATURES)
    out["want"] = multi("want", WANT)
    out["langs"] = {}
    for r in rows:
        out["langs"][r.get("lang") or "en"] = out["langs"].get(r.get("lang") or "en", 0) + 1
    return out
