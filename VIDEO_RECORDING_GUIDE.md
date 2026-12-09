# Video Recording Guide for VeriClaim Demo

**Target duration:** 3-5 minutes  
**Tool recommended:** OBS Studio (free) or Windows Game Bar (built-in)

---

## Quick Setup

### Option 1: Windows Game Bar (Built-in, Easiest)
1. Press `Win + G` to open Game Bar
2. Click the **Record** button (or press `Win + Alt + R`)
3. Recording saves to `C:\Users\<username>\Videos\Captures\`

### Option 2: OBS Studio (More control)
1. Download: https://obsproject.com/download
2. Add Source → Display Capture (full screen) or Window Capture (browser only)
3. Click **Start Recording**
4. Recording saves to your Videos folder

---

## Recording Script (3-5 minutes)

### Preparation (before recording)
```bash
cd C:/Users/user/Desktop/Files/AXAHackathon-integration
. .venv/Scripts/activate  # or source .venv/bin/activate
streamlit run app.py --server.address 127.0.0.1
```

Wait for Streamlit to load at http://127.0.0.1:8501

---

### Recording Timeline

#### 0:00-0:15 — Introduction (15 seconds)
**Say:** "VeriClaim by Team Alpha Tech. Automated automobile claim triage with traceable decisions."

**Show:** App homepage with VeriClaim title

---

#### 0:15-1:00 — Case 1: Covered & Automatic (45 seconds)

**Action:**
1. Select `CLM-SYN-001` from dropdown
2. Show claim form: collision 2026-11-17, €1850
3. Show attachments: damage-left-side.svg, repair-estimate.txt
4. Click **Run assessment**

**Say:** "Case 1: Covered collision with valid estimate. The system calculates €1850 minus €300 deductible equals €1550 eligible."

**Point out on screen:**
- ✅ Coverage: covered
- ✅ Route: automatic
- ✅ Eligible amount: €1550.00
- ✅ Cited clauses: C-01 (collision coverage), C-05 (deductible)
- Expand **Evidence ev-document-490d89f63885bc4236071b50**
- Show source reference: `repair-estimate.txt#L4-L6`

**Say:** "Evidence is anchored to document line ranges. Citations are verified."

---

#### 1:00-1:40 — Case 2: Missing Evidence (40 seconds)

**Action:**
1. Select `CLM-SYN-002`
2. Show: Only image, no repair estimate
3. Click **Run assessment**

**Say:** "Case 2: Missing repair estimate. System routes to human review without inventing results."

**Point out:**
- ⚠️ Coverage: undetermined
- ⚠️ Route: human_review
- Blockers: "Provide a repair estimate amount"
- Advisory: "Image recorded; no visual damage analysis performed"
- Clause C-03: Evidence requirement

**Say:** "Missing evidence does not prove fraud. It requires human review."

---

#### 1:40-2:30 — Case 3: Contradictions & Fraud Review (50 seconds)

**Action:**
1. Select `CLM-SYN-003`
2. Show claim form: incident 2026-11-25, declared €9800
3. Click **Run assessment**

**Say:** "Case 3: Two contradictions detected. Declared amount €9800, but estimate shows €1850. Estimate dated November 18th, seven days BEFORE the incident on November 25th."

**Point out:**
- 🚨 Route: fraud_review
- 🚨 Fraud score: 0.90 (heuristic, NOT a probability)
- Risk signals:
  - "declared_amount vs estimate: 9800 vs 1850"
  - "estimate_date 2026-11-18 is before incident_date 2026-11-25"
- Coverage: undetermined
- Explanation: "Investigation required, not proof of fraud"

**Say:** "0.45 per contradiction, total 0.9. This is a signal for investigation, NOT an accusation of fraud."

---

#### 2:30-3:00 — Case 4: Exclusion (30 seconds)

**Action:**
1. Select `CLM-SYN-004`
2. Show: mechanical_failure type
3. Click **Run assessment**

**Say:** "Case 4: Mechanical failure without collision. Policy covers only third-party liability."

**Point out:**
- ❌ Coverage: not_covered
- ✅ Route: automatic (clear exclusion)
- Clause C-02: "Mechanical failure without an insured collision is excluded"

**Say:** "Clear exclusion with cited clause."

---

#### 3:00-3:30 — Citation Validation & Architecture (30 seconds)

**Action:**
1. Click **Download result JSON** on any case
2. Open downloaded file briefly to show structure
3. Navigate back, expand **Extraction usage / provenance**

**Say:** "Every decision includes validated citations. The arbiter never sees raw attachments—only structured evidence. All evidence IDs and clause IDs must exist and resolve to actual sources."

**Show:** Evidence citations with source references

---

#### 3:30-3:45 — Metrics Summary (15 seconds)

**Say:** "On four synthetic cases: 100% coverage accuracy, 100% routing accuracy, zero automatic decision errors. 120 tests passed. Local extraction: 2.3 milliseconds average latency."

**Show:** Terminal or mention without switching away from app:
```
pytest -q tests/ --tb=no
# Shows: 120 passed
```

---

#### 3:45-4:00 — Limitations & Closing (15 seconds)

**Say:** "Current limitations: no image analysis, no OCR, four development cases only. The prototype demonstrates evidence-led decision process with traceable citations. Ready for evaluation."

**Show:** App homepage or results screen

---

## Post-Recording

### Compress video (optional)
If file is too large:

**HandBrake (free):**
1. Download: https://handbrake.fr/
2. Open video file
3. Preset: "Fast 1080p30" or "Fast 720p30"
4. Click **Start Encode**
5. Output: ~10-30 MB for 3-5 min video

**FFmpeg command line:**
```bash
ffmpeg -i demo.mp4 -vcodec libx264 -crf 28 -preset fast demo_compressed.mp4
```

---

## Tips for Clean Recording

### Before you start:
- ✅ Close unnecessary browser tabs
- ✅ Disable notifications (Windows: Settings → System → Notifications)
- ✅ Use full screen browser (F11)
- ✅ Clear browser cache/cookies if Streamlit looks cluttered
- ✅ Have a glass of water ready
- ✅ Practice once without recording

### During recording:
- ✅ Speak clearly and steadily
- ✅ Pause 2 seconds between cases
- ✅ Point cursor at key metrics as you say them
- ✅ Don't rush—it's only 3-5 minutes
- ✅ If you make a mistake, just start that section again

### What to avoid:
- ❌ Don't apologize or restart mid-recording
- ❌ Don't mention personal details or file paths
- ❌ Don't show the .env file or API keys
- ❌ Don't claim features you haven't implemented
- ❌ Don't exceed 5 minutes total

---

## Alternative: Screenshots + Narration

If video recording isn't working:

1. Take screenshots of each case result
2. Create a PowerPoint/PDF with:
   - Slide 1: Title (VeriClaim - Alpha Tech)
   - Slide 2-5: One case per slide with screenshot + annotations
   - Slide 6: Metrics summary
   - Slide 7: Architecture diagram
3. Record narration using same script above
4. Or present slides live during evaluation

---

## File Naming

**Video file:** `VeriClaim_Demo_Alpha_Tech.mp4`  
**Location:** Save to Desktop for easy access during submission

---

## Verification Before Submission

Watch your recording and check:
- [ ] All 4 cases shown clearly
- [ ] Key metrics visible (coverage, route, amounts)
- [ ] Evidence citations demonstrated
- [ ] Limitations mentioned
- [ ] Audio clear and understandable
- [ ] No personal info or secrets visible
- [ ] Duration 3-5 minutes
- [ ] File size reasonable (under 100 MB preferred)

---

## Questions?

If organizers request the video:
- Upload to private YouTube/Vimeo link, or
- Include in final submission email, or
- Share via Google Drive/OneDrive link

**Do not commit large video files to GitHub.**

---

## Ready?

1. Start Streamlit
2. Open Game Bar (Win + G) or OBS
3. Click Record
4. Follow the script above
5. Stop recording
6. Watch once to verify
7. Done!

Good luck! 🎥
