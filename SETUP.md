# Setup guide — ghar ka laptop + phone par live link

**Kya AI chahiye? Nahi.**
- Ye tool plain Python rules par chalta hai.
- Data free sources se aata hai: Yahoo Finance aur NSE.
- Koi API key, login ya subscription nahi lagta. Sirf Windows laptop, internet aur Python chahiye.

---

## Part 1 — Laptop par chalana (sab ke liye)

**Step 1. Python install karein (ek baar)**
1. https://www.python.org/downloads/ se latest Python 3 download karein (3.10 ya naya).
2. Installer me **"Add python.exe to PATH"** zaroor tick karein.
3. Install par click karein.

**Step 2. Zip extract karein**
- Kisi simple folder me extract karein, jaise `D:\SwingScanner`.

**Step 3. `setup_windows.bat` par double-click karein**
- Ye ek private Python environment (`.venv`) banata hai, libraries install karta hai aur tests chalata hai.
- 2–5 minute lagte hain.
- Aakhir me "Setup ho gaya" dikhna chahiye.

**Step 4. Apni settings daalein**
- `settings.bat` ko Notepad me kholein (right-click → Edit).
- `CAPITAL` (aapka trading capital) aur `RISK` (har trade me % risk) badlein.

**Step 5. Pehla scan: `run_scan.bat` par double-click karein**
- Trading day par 3:45 PM ke baad chalayein. Usse pehle chalane par pichhle din ke close par scan hota hai.
- ~1 minute me report browser me khul jaati hai.
- Report ki files:
  - `docs\index.html`: latest report
  - `docs\archive.html`: purani reports
  - `reports\`: CSV files

**Step 6. Roz automatic: `schedule_task.bat` par double-click karein**
- Ab har trading weekday (Mon–Fri) shaam 7 PM ko scan apne aap chalega.
- Laptop band ya sleep me ho to agli baar on hone (aur login) par chalega.
- Log `logs\scan.log` me hota hai.
- **NSE holiday par:** scan pichhle trading din ka data dobara dikhata hai. Ye normal hai.
- **Sirf hafte me ek baar (Friday) chahiye:** folder me Command Prompt kholkar ye chalayein:
  ```
  schedule_task.bat -Days Friday
  ```
- **Band karna:** `remove_task.bat`.

Yahan tak report sirf laptop par dikhti hai. Phone par dekhne ke liye Part 2 karein.

---

## Part 2 — Phone par live link (GitHub Pages, free)

Do raaste hain. Inme se **ek** chunein, dono nahi.

### Raasta A (recommended): GitHub ke server par chalega — laptop on rakhne ki zaroorat nahi

Har trading weekday (Mon–Fri) 7 PM IST ke baad GitHub ka server scan chalayega aur website update karega.

1. https://github.com par free account banayein.
2. **GitHub Desktop** install karein (https://desktop.github.com) aur usme login karein.
3. GitHub Desktop me folder ko repository banayein aur publish karein:
   1. **File → Add local repository** → apna `SwingScanner` folder chunein.
   2. "create a repository" par click karein → **Create repository**.
   3. Neeche **Commit to main** dabayein.
   4. **Publish repository** dabayein. "Keep this code private" ka tick **hata dein**, phir Publish.
   - `.cache`, `.venv` aur `logs` apne aap upload nahi honge (`.gitignore`).
4. Browser me repo kholein → **Settings → Pages** → "Build and deployment" → Source: **GitHub Actions**.
5. **Settings → Actions → General** → "Workflow permissions": **Read and write permissions** → Save.
6. **Actions** tab → **Swing scan** → **Run workflow**. 3–5 minute me green tick aana chahiye.
7. Aapka link `https://<aapka-username>.github.io/<repo-ka-naam>/` hoga. Ise phone ke browser me kholein → menu → **Add to Home screen**. Ab ye app jaisa khulega.

**Capital/risk badalna:**
- GitHub website par `.github/workflows/swing-scan.yml` kholein → pencil icon.
- `CAPITAL` aur `RISK` badlein → Commit.

**Sirf hafte me ek baar (Friday) chahiye:**
- Usi file me `cron: "37 13 * * 1-5"` ko `cron: "37 13 * * 5"` kar dein.

**Fail ho jaye to:**
- GitHub aapko email bhejega.
- Aksar Yahoo GitHub ke server ko thodi der block kar deta hai. **Run workflow** dobara dabayein.
- Baar-baar fail ho to Raasta B lein.

Raasta A me laptop wala scheduled task (Part 1, Step 6) zaroori nahi hai.

### Raasta B: Laptop scan kare, GitHub par sirf website upload ho

Jab Raasta A me Yahoo ka data na mile, tab ye raasta lein.

1. Raasta A ke Step 1–3 karein.
2. **Git for Windows** install karein (https://git-scm.com/download/win), default options ke saath.
3. Repo → **Settings → Pages** → Source: **Deploy from a branch** → Branch `main`, folder `/docs` → Save.
4. Repo → **Actions → Swing scan** → "..." → **Disable workflow**. Isse cloud wala run band ho jayega.
5. `settings.bat` me `PUBLISH=1` kar dein.
6. Folder me Command Prompt kholkar ek baar `git push` chalayein. Browser me GitHub login maangega — login karein. Ye sirf pehli baar hota hai.
7. `schedule_task.bat` chalayein.

Ab har trading weekday (Mon–Fri) shaam laptop scan karega aur website push karega. Link Raasta A wala hi rahega.

### Privacy — zaroor padhein

- GitHub Pages ka link **public** hota hai. Jiske paas link hai woh dekh sakta hai. Private repo ke saath bhi site public hi rehti hai.
- Report me picks aur aapke capital ke hisaab se quantity dikhti hai. Apna asli capital nahi dikhana ho to `CAPITAL` ko 100000 jaisa standard number rakhein aur quantity khud scale kar lein.
- Login-protected private link chahiye to Cloudflare Pages + Cloudflare Access (free, email OTP) se ho sakta hai. Iska setup thoda lamba hai.

---

## Roz ka use

- **Report kab dekhein:** roz raat 7 PM ke baad.
- **Entry:** "Buy above" level par, agle 2 session (Monday–Tuesday) me hi valid hai.
- **Market regime Bullish na ho:** report picks nahi deti, sirf watchlist dikhati hai. Ye jaan-boojh kar hai (backtest me drawdown kam raha).
- **Order se pehle:** apne broker ke chart par level confirm karein, aur results date, news aur F&O ban khud check karein.

## Dikkatein aur hal

| Message | Matlab / hal |
|---|---|
| "Python 3.10 ya naya nahi mila" | Python install karein, "Add to PATH" tick karke |
| "Nifty 50 data nahi mila" | Internet ya Yahoo ki dikkat — 10–15 min baad dobara chalayein |
| "Using bundled ... list" (log me) | niftyindices.com nahi khula; tool ki apni list use hui — chalega |
| Delivery % report me nahi | NSE archive ne data nahi diya — baaki report theek hai |
| Scheduled run nahi chala | Task Scheduler app → "SwingScanner" → History; ya `logs\scan.log` dekhein |

**Naya version aaye to:**
1. Purane folder ki `docs\` aur `settings.bat` sambhal kar rakhein.
2. Baaki files replace karein.
3. `setup_windows.bat` ek baar chalayein.

Ye sirf educational/research ke liye hai, SEBI-registered investment advice nahi hai.
