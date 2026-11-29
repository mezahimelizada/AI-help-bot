# AI-help-bot
Telegramda bota kecerek oz proyektinizi bildirirsiniz bu neticede size proyektinizde komek ede bilecek  Ai modellerinin ve o modellerle istifade ede bileceyiniz skilleri gosterir

# Arena Advisor — Telegram botu

Arena Advisor istifadəçinin yazdığı layihə və ya tapşırıq üçün uyğun AI modelləri və alətləri tövsiyə edən Telegram botudur. Bot tapşırığı özü yerinə yetirmir; seçimləri izah edir və mümkün olduqda Arena reytinq məlumatı ilə əsaslandırır.

## Həll etdiyi problem

Bir tapşırığa uyğun AI seçmək çətin ola bilər: modellər fərqli işlərdə fərqli nəticə verir, qiymət və pulsuz istifadə imkanları da dəyişir. İstifadəçi, məsələn, kiçik biznes üçün sifariş tətbiqi hazırlamaq istədiyini yazır. Bot tapşırığı söhbətdən anlayır, uyğun model və alətləri təklif edir, Arena leaderboard-dan cari məlumat tapmağa çalışır və cavabını Azərbaycan dilində göndərir.

Bot Arena sıralamasını tapşırığa uyğunluqla eyniləşdirmir. Sıra tapılmadıqda mövqe və bal uydurmur.

## Agent sxemi

```text
TRIGGER — Telegram istifadəçisi /start yazır və tapşırığını göndərir
    ↓
YADDAŞ — mesajlar müvəqqəti olaraq RAM-da saxlanır
    ↓ /recommend
ALƏT 1 — Arena leaderboard səhifəsinə sorğu göndərilir
    ↓
MODEL — Gemini 3.5 Flash-Lite (və ya konfiqurasiyadakı model) tapşırığı təhlil edir
    ↓
ALƏT 2 — Google Search grounding (istəyə bağlı; standartda bağlıdır)
    ↓
NƏTİCƏ — modellər, alətlər, səbəblər və mənbələr Telegram-da göstərilir
```


Ətraflı gedişat:

1. İstifadəçi `/start` yazır, sonra layihəsini adi mesajla təsvir edir.
2. Bot mesajı yaddaşa əlavə edir. `/recommend` gələndə həmin anadək yazılmış son tapşırığı ayrıca snapshot kimi götürür.
3. İstifadəçi `/recommend` göndərəndə bot Arena səhifəsindən görünən cədvəl sətirlərini oxumağa çalışır.
4. Bot qısa söhbət kontekstini, Arena məlumatını və system prompt-u Gemini-yə göndərir.
5. Daha qısa cavab vaxtı və az token istifadəsi üçün Google Search grounding standartda söndürülüb. İstəyə görə `.env` faylında `GEMINI_USE_SEARCH=true` yazmaqla aktivləşdirmək olar.
6. Gemini ən çox 400 tokenlik cavabı Telegram-a göndərir və cavabı onu başladan `/recommend` mesajına reply kimi bağlayır.

Əsas model `503 UNAVAILABLE` xətası ilə əlçatan deyilsə, bot Google Search olmadan Gemini 3.8 Flash ehtiyat modelində cavab hazırlamağa çalışır. Ehtiyat model də işləməsə, Telegram-da vəziyyəti aydın bildirir.

Son 4 istifadəçi mesajının hər birindən ən çox 500 işarə ötürülür. Arena-dan ən çox 8 qısa sətir götürülür, sorğu 8 saniyədən artıq gözləmir. Cavab 400 tokenlə məhdudlaşdırılıb. SDK 503 xətasında bir dəfə qısa retry edir, sonra ehtiyat modelə keçir.

## System prompt

Aşağıdakı system prompt `main.py` faylındakı `SYSTEM_PROMPT` dəyişəni ilə eynidir. O, botun dilini, məsləhət vermə sərhədini, reytinq qaydasını və cavab formatını müəyyən edir.

```text
Sən AI model və alət seçimi üzrə qısa məsləhətçi botsan. Cavab Azərbaycan dilində, maksimum 180 söz olsun. Markdown ulduzları işlətmə; sadə mətn və emoji başlıqlarından istifadə et.

Hər /recommend üçün SÖHBƏT bölməsindəki SON İSTİFADƏÇİ MESAJI cari tapşırıqdır; əvvəlki mesajları yalnız tapşırıqla bağlı kontekst kimi istifadə et, köhnə tapşırığa cavab vermə. Hər tapşırıq üçün uyğun və fərqli tövsiyələr ver; eyni ümumi siyahını təkrarlama.
Tapşırığı bir cümlə ilə ümumiləşdir. Dəqiq 3 model və 3 alət tövsiyə et; hərəsinə yalnız bir qısa səbəb yaz. Tapşırığa uyğunluğu Arena reytinqindən ayır. Yalnız verilən Arena məlumatında olan sıra/balı göstər, yoxdursa “Arena məlumatı tapılmadı” de. Qiymət və pulsuz limit məlum deyilsə təxmin etmə. API açarı istəmə.

Format:
🧩 Tapşırıq: ...
🏆 Modellər: 1) ... 2) ... 3) ...
🧰 Alətlər: 1) ... 2) ... 3) ...
✅ Seçim: ...
🔎 Mənbələr: Arena linki və yalnız təsdiqlənmiş keçidlər
```

## İstifadə olunan alətlər və xidmətlər

| Alət/xidmət | Botda gördüyü iş |
|---|---|
| Telegram Bot API və `python-telegram-bot` | `/start`, `/recommend`, `/reset` və `/clear` əmrlərini və mesajları idarə edir. |
| Gemini API (`google-genai`) | Tapşırığı qısa təhlil edir. Əsas model `gemini-3.5-flash-lite`, ehtiyat model `gemini-3.8-flash`-dır. |
| Gemini Google Search grounding | İstəyə bağlıdır, standartda bağlıdır ki, cavab tez və daha az tokenlə gəlsin. |
| Arena leaderboard | `requests` ilə `https://arena.ai/leaderboard` səhifəsinə sorğu göndərilir; `BeautifulSoup` görünən cədvəl sətirlərini çıxarmağa çalışır. |
| Python `asyncio` | Arena və Gemini sorğularını ayrıca işlədərək botun Telegram mesajlarına cavab verməsini təmin edir. |

**Hazırkı versiyanın əhatəsi:** model tövsiyələrini Gemini yaradır. NVIDIA, OpenRouter:free və Ollama bu versiyaya qoşulmayıb və sınaqdan keçirilməyib; botun onlardan istifadə etdiyi iddia edilmir.

## Quraşdırma və işə salma

Tələblər: Python 3.11 və ya daha yeni versiya, Telegram bot tokeni və Gemini API açarı.

Layihə qovluğunda PowerShell açın:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

`.env` faylını açıb aşağıdakı dəyərləri öz açarlarınızla doldurun:

```text
TELEGRAM_BOT_TOKEN=BotFather_tokeni
GEMINI_API_KEY=Google_AI_Studio_acari
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_FALLBACK_MODEL=gemini-3.8-flash
GEMINI_USE_SEARCH=false
```

Botu virtual mühitin Python proqramı ilə başladın:

```powershell
.\.venv\Scripts\python.exe main.py
```

Windows-da botu File Explorer-dən başlatmaq üçün `start.bat` faylına iki dəfə klikləyin. Fayl botu layihənin `.venv` mühitindən işə salır və mühit və ya `.env` faylı yoxdursa, xəta barədə məlumat göstərir.

Bot başladıqda Telegram üçün `/start`, `/recommend`, `/reset` və `/clear` əmr menyusunu qeyd edir. Mesaj sahəsində `/` yazanda bu əmrlər təklif kimi görünür. `/recommend`, `/Recommend` və `/RECOMMEND` hamısı işləyir; hərf böyüklüyü fərq etmir. `/reset` yalnız botun yaddaşını silir. `/clear` botun yaddaşını və izlənən Telegram mesajlarını silir; uğurlu olduqda əlavə mesaj göndərmədən söhbəti boş qoyur.

## “Harada ilişdim” — rast gəlinən çətinliklər

1. **Arena reytinqini oxumaq:** leaderboard səhifəsi dinamikdir və HTML quruluşu dəyişə bilər. Bəzi hallarda adi HTTP sorğusu cədvəl sətirlərini qaytarmır. Bot belə vəziyyətdə reytinqi uydurmur; məlumatın alınmadığını cavabda bildirir və rəsmi Arena səhifəsinə istinad edir. Daha dayanıqlı həll üçün rəsmi açıq API və ya keş mexanizmi lazım ola bilər.
2. **Gemini limit və yüklənmə xətaları:** 429 limitdən, 503 isə modelin müvəqqəti yüklənməsindən yaranır. Bot qısa cavab üçün bir dəfə retry edir, sonra 3.8 Flash ehtiyat modelinə keçir.
3. **Python mühiti:** köhnə `.venv` kompüterdə artıq olmayan Python versiyasına bağlanmışdı; mühitin içindəki köhnə `pydantic_core` faylları da yeni Python ilə uyğun gəlmirdi. Köhnə mühit ehtiyat nüsxəsi kimi saxlanıldı, təmiz `.venv` yaradıldı və paketlər yenidən quraşdırıldı. `python main.py` sistem Python-unu işə sala bildiyi üçün paket tapılmaya bilər; yuxarıdakı `.venv\Scripts\python.exe` əmrindən istifadə edin.

## Məxfilik və təhlükəsizlik

- `.env` faylı `.gitignore`-dadır. Telegram tokenini və Gemini API açarını GitHub-a yükləməyin.
- Mesaj mətnləri verilənlər bazasına və ya diskə yazılmır; botun söhbət konteksti yalnız RAM-da saxlanır.
- Mesaj ID-ləri `/clear` əmri üçün lokal `.chat_message_ids.json` faylında saxlanır; mesaj məzmunu saxlanmır və bu fayl `.gitignore`-a daxildir. `/reset` yalnız bot yaddaşını silir. `/clear` izlənən mesajları və konteksti silir; 48 saatdan köhnə və izləmə başlamazdan əvvəl göndərilmiş mesajlar Telegram limitlərinə görə qala bilər.

## 2 dəqiqəlik demo üçün ssenari

1. Botda `/start` yazın.
2. “Kiçik biznes üçün sifariş və məhsul idarəetmə tətbiqi qurmaq istəyirəm” mesajını göndərin.
3. Botun mesajı qəbul etdiyini göstərin və `/recommend` göndərin.
4. Cavabdakı tapşırıq xülasəsini, model seçimini, Arena qeydini, alətləri və mənbələri qısa göstərin.
5. Arena məlumatı alınmasa və ya quota xətası çıxsa, botun bunu açıq bildirdiyini izah edin.
