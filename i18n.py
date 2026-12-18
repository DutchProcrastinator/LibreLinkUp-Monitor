"""Dutch translations for the dashboard UI.

Keys are the exact English strings used in the dashboard (static text, tooltips
and JS fragments). ``{name}`` placeholders are filled in by the dashboard's
``t(text, vars)`` helper. English is the fallback, so missing keys stay English.
"""

from __future__ import annotations

NL: dict[str, str] = {
    # Page / disclaimer
    "LibreLinkUp Monitor — Glucose Dashboard": "LibreLinkUp Monitor — Glucosedashboard",
    "Not a Medical Tool": "Geen medisch hulpmiddel",
    "This dashboard is for informational and personal tracking purposes only. It is not a medical device and must not be used for diagnosis, treatment, or insulin dosing decisions. Use at your own risk.": (
        "Dit dashboard is uitsluitend bedoeld voor informatie en persoonlijke registratie. Het is geen medisch "
        "hulpmiddel en mag niet worden gebruikt voor diagnose, behandeling of beslissingen over insulinedosering. "
        "Gebruik op eigen risico."
    ),
    "Don't show this again": "Niet meer tonen",
    "I Understand": "Ik begrijp het",
    # Header / nav
    "+ Add Meal": "+ Maaltijd toevoegen",
    "Glucose unit": "Glucose-eenheid",
    "Language": "Taal",
    "Source:": "Bron:",
    "Overview": "Overzicht",
    "Lab Results": "Labuitslagen",
    # Status bar
    "Now:": "Nu:",
    "Last refresh:": "Laatst vernieuwd:",
    "(next in": "(volgende over",
    "s)": "s)",
    "Last new data:": "Laatste nieuwe data:",
    "No data": "Geen data",
    "paused": "gepauzeerd",
    "{n}s ago": "{n}s geleden",
    "{n}m ago": "{n}m geleden",
    "{h}h {m}m ago": "{h}u {m}m geleden",
    "in {n}s": "over {n}s",
    "in {n}m": "over {n}m",
    # Range controls
    "Last 24h": "Laatste 24u",
    "Last 7d": "Laatste 7d",
    "Last 14d": "Laatste 14d",
    "Last 1m": "Laatste 1m",
    "Last 1y": "Laatste 1j",
    "All Data": "Alle data",
    "Custom": "Eigen",
    "Custom range value": "Eigen bereik (waarde)",
    "Custom range unit": "Eigen bereik (eenheid)",
    "hours": "uren",
    "days": "dagen",
    "weeks": "weken",
    "months": "maanden",
    "quarters": "kwartalen",
    "years": "jaren",
    "Apply": "Toepassen",
    "Previous period": "Vorige periode",
    "Next period": "Volgende periode",
    "Current period": "Huidige periode",
    # KPI cards
    "Latest Glucose": "Laatste glucose",
    "Your most recent CGM glucose reading. Colors: Green 3.9–10.0 mmol/L | Yellow >10.0–13.9 mmol/L | Orange >13.9 mmol/L | Red <3.9 mmol/L.": (
        "Je meest recente CGM-glucosewaarde. Kleuren: groen 3,9–10,0 mmol/L | geel >10,0–13,9 mmol/L | "
        "oranje >13,9 mmol/L | rood <3,9 mmol/L."
    ),
    "at {time} · {rate} {unit}/min": "om {time} · {rate} {unit}/min",
    "Time in Range (3.9–10.0)": "Tijd in bereik (3,9–10,0)",
    "Time in Range (70–180)": "Tijd in bereik (70–180)",
    "The percentage of readings spent in your target glucose range (3.9–10.0 mmol/L). Most adults aim for >70% (~17 hours/day), though >50% may be used for older or high-risk adults. Even a 5% increase is clinically meaningful—always check alongside Time Below Range (<4% below 3.9 mmol/L). Colors: Green >70% | Yellow 50%–70% | Orange <50%.": (
        "Het percentage metingen binnen je doelbereik (3,9–10,0 mmol/L). De meeste volwassenen streven naar "
        ">70% (~17 uur/dag); >50% kan gelden voor ouderen of mensen met een hoger risico. Zelfs 5% erbij is "
        "klinisch relevant — kijk altijd ook naar de tijd onder het bereik (<4% onder 3,9 mmol/L). Kleuren: "
        "groen >70% | geel 50%–70% | oranje <50%."
    ),
    "Very Low (<3.0): {p}% ({d} · target <1%)": "Zeer laag (<3,0): {p}% ({d} · doel <1%)",
    "Low (3.0–3.8): {p}% ({d} · target <4% incl. Very Low)": "Laag (3,0–3,8): {p}% ({d} · doel <4% incl. zeer laag)",
    "In Range (3.9–10.0): {p}% ({d} · target >70%)": "In bereik (3,9–10,0): {p}% ({d} · doel >70%)",
    "High (10.1–13.9): {p}% ({d} · target <25% incl. Very High)": "Hoog (10,1–13,9): {p}% ({d} · doel <25% incl. zeer hoog)",
    "Very High (>13.9): {p}% ({d} · target <5%)": "Zeer hoog (>13,9): {p}% ({d} · doel <5%)",
    "{h}h {m}m/day": "{h}u {m}m/dag",
    "{m}m/day": "{m}m/dag",
    "VL {a}% · L {b}% · H {c}% · VH {d}%": "ZL {a}% · L {b}% · H {c}% · ZH {d}%",
    "Average Glucose": "Gemiddelde glucose",
    "Average Glucose by Hour": "Gemiddelde glucose per uur",
    "The mean of all your CGM glucose readings over the selected time period. It closely tracks with long-term A1C—for reference, an average of ~8.6 mmol/L (154 mg/dL) corresponds to an A1C of 7.0%, and ~10.2 mmol/L (183 mg/dL) to 8.0%. Colors: Green 3.9–8.6 | Yellow 8.7–10.2 | Orange >10.2 | Red <3.9 mmol/L.": (
        "Het gemiddelde van al je CGM-metingen in de gekozen periode. Het volgt het langetermijn-HbA1c nauw — "
        "ter referentie: gemiddeld ~8,6 mmol/L (154 mg/dL) komt overeen met HbA1c 7,0% en ~10,2 mmol/L "
        "(183 mg/dL) met 8,0%. Kleuren: groen 3,9–8,6 | geel 8,7–10,2 | oranje >10,2 | rood <3,9 mmol/L."
    ),
    "{n} readings · {pct}% active": "{n} metingen · {pct}% actief",
    "{n} readings · ": "{n} metingen · ",
    "{pct}% active": "{pct}% actief",
    "Active Sensor Time (target ≥70%)": "Actieve sensortijd (doel ≥70%)",
    "Est. GMI (HbA1c)": "Geschatte GMI (HbA1c)",
    "Estimates what your lab A1C would be if your current glucose levels continued for the next 30 days. Most adults target <7.0%, though GMI and lab A1C can differ—and a low GMI is only favorable when not driven by frequent lows. Colors: Green <7.0% | Yellow 7.0%–8.0% | Orange >8.0%.": (
        "Schat wat je lab-HbA1c zou zijn als je huidige glucosewaarden de komende 30 dagen gelijk blijven. De "
        "meeste volwassenen streven naar <7,0%, maar GMI en lab-HbA1c kunnen verschillen — en een lage GMI is "
        "alleen gunstig als die niet door vaak lage waarden komt. Kleuren: groen <7,0% | geel 7,0%–8,0% | "
        "oranje >8,0%."
    ),
    "Preliminary: needs 14d & ≥70% active": "Voorlopig: vereist 14d & ≥70% actief",
    "3.31 + 0.02392 × mg/dL": "3,31 + 0,02392 × mg/dL",
    "Lab A1C reflects ~2-3 months of glycemia; GMI reflects the selected CGM window (most reliable at 14 days with >= 70% active sensor time).": (
        "Lab-HbA1c weerspiegelt ~2–3 maanden glucose; GMI weerspiegelt het gekozen CGM-venster (het "
        "betrouwbaarst bij 14 dagen met >= 70% actieve sensortijd)."
    ),
    "vs. Last Lab: {a}% ({m} mmol/mol) on {d} ({dp}% / {dm} mmol/mol)": "t.o.v. laatste lab: {a}% ({m} mmol/mol) op {d} ({dp}% / {dm} mmol/mol)",
    "Variability (CV%)": "Variabiliteit (CV%)",
    "Measures how much your glucose swings up and down relative to your average (standard deviation ÷ mean). A %CV of ≤36% is considered stable, while >36% signals higher glycemic variability and greater risk of hypoglycemia. Colors: Green ≤36% | Yellow >36%.": (
        "Meet hoe sterk je glucose op en neer schommelt ten opzichte van je gemiddelde (standaarddeviatie ÷ "
        "gemiddelde). Een CV van ≤36% geldt als stabiel; >36% wijst op grotere glucosevariabiliteit en een "
        "hoger risico op hypo's. Kleuren: groen ≤36% | geel >36%."
    ),
    "Min {a} · Max {b}": "Min {a} · Max {b}",
    "Day / Night Split": "Dag / nacht",
    "Time in Range (3.9–10.0 mmol/L) and average glucose split between Daytime (06:00–22:00) and Overnight (22:00–06:00).": (
        "Tijd in bereik (3,9–10,0 mmol/L) en gemiddelde glucose, verdeeld over overdag (06:00–22:00) en "
        "'s nachts (22:00–06:00)."
    ),
    "Day 06:00–22:00 · Night 22:00–06:00": "Dag 06:00–22:00 · Nacht 22:00–06:00",
    "Day: {x}": "Dag: {x}",
    "Night: {x}": "Nacht: {x}",
    "Episodes (≥15 min)": "Episodes (≥15 min)",
    "Distinct Low (<3.9 mmol/L) and High (>10.0 mmol/L) episodes lasting at least 15 minutes.": (
        "Afzonderlijke lage (<3,9 mmol/L) en hoge (>10,0 mmol/L) episodes van minstens 15 minuten."
    ),
    "Distinct events ≥15m": "Aparte gebeurtenissen ≥15m",
    "{n} Low": "{n} laag",
    "{n} High": "{n} hoog",
    # Charts
    "Glucose Curve (mmol/L) with Target Band (3.9–10.0)": "Glucosecurve (mmol/L) met doelbereik (3,9–10,0)",
    "Glucose Curve (mg/dL) with Target Band (70–180)": "Glucosecurve (mg/dL) met doelbereik (70–180)",
    "24-Hour Overlay": "24-uursoverlay",
    "AGP Median & IQR (25th–75th)": "AGP-mediaan & IQR (25e–75e)",
    "Average Glucose by Hour (mmol/L)": "Gemiddelde glucose per uur (mmol/L)",
    "Average Glucose by Hour (mg/dL)": "Gemiddelde glucose per uur (mg/dL)",
    "Avg Glucose (mmol/L)": "Gem. glucose (mmol/L)",
    "Avg Glucose (mg/dL)": "Gem. glucose (mg/dL)",
    "Glucose": "Glucose",
    "Meal": "Maaltijd",
    "Note": "Notitie",
    "Lab Draw": "Bloedafname",
    "75th Percentile": "75e percentiel",
    "IQR (25th–75th)": "IQR (25e–75e)",
    "Median (50th)": "Mediaan (50e)",
    "Hour of Day": "Uur van de dag",
    "{g}g carbs": "{g}g koolhydraten",
    "non-numeric food": "voeding zonder getal",
    "Lab: {mmol} mmol/L ({mg} mg/dL)": "Lab: {mmol} mmol/L ({mg} mg/dL)",
    "Same-day CGM avg: {x}": "CGM-gemiddelde zelfde dag: {x}",
    "N/A": "n.v.t.",
    "Baseline: {b} {u}": "Basiswaarde: {b} {u}",
    "Peak: {p} {u} after {h} h": "Piek: {p} {u} na {h} u",
    "Recovered to baseline after {h} h": "Hersteld tot basiswaarde na {h} u",
    "Not recovered within {h}h (or before next meal)": "Niet hersteld binnen {h}u (of vóór de volgende maaltijd)",
    "Recovery still in progress": "Herstel nog bezig",
    "No notable rise after this meal": "Geen noemenswaardige stijging na deze maaltijd",
    "No glucose data around this meal": "Geen glucosedata rond deze maaltijd",
    "Always in Target (3.9–10.0):": "Altijd binnen doel (3,9–10,0):",
    "Always Above Target (>10.0):": "Altijd boven doel (>10,0):",
    "None": "Geen",
    # Labs
    "Last Lab HbA1c vs. Est. GMI": "Laatste lab-HbA1c vs. geschatte GMI",
    "No lab HbA1c data": "Geen lab-HbA1c-data",
    "Last Lab Glucose vs. CGM Avg": "Laatste lab-glucose vs. CGM-gemiddelde",
    "No lab glucose data": "Geen lab-glucosedata",
    "Days Since Last Lab": "Dagen sinds laatste lab",
    "ADA recommends A1C testing every 3 months when not at goal or after treatment changes, and at least twice a year when stable at goal.": (
        "De ADA adviseert elke 3 maanden een HbA1c-meting als het doel niet is bereikt of na een wijziging in "
        "de behandeling, en minstens twee keer per jaar als je stabiel op doel zit."
    ),
    "HbA1c Trend (All Historical Draws)": "HbA1c-verloop (alle eerdere afnames)",
    "Lab Glucose History (All Historical Draws)": "Lab-glucose geschiedenis (alle eerdere afnames)",
    "Lab Glucose vs. eAG & Prior 14d CGM GMI": "Lab-glucose vs. eAG & GMI van voorgaande 14d CGM",
    "Date": "Datum",
    "Lab HbA1c": "Lab-HbA1c",
    "Calculated eAG": "Berekende eAG",
    "Lab Glucose": "Lab-glucose",
    "Prior 14d CGM GMI": "GMI voorgaande 14d CGM",
    "Notes": "Notities",
    "No lab records loaded.": "Geen labgegevens geladen.",
    "No lab HbA1c records loaded.": "Geen lab-HbA1c-gegevens geladen.",
    "Divergence": "Afwijking",
    "Lab A1C and 14d CGM GMI diverge — possible causes include red blood cell lifespan, iron deficiency, anemia, or acute glucose swings.": (
        "Lab-HbA1c en 14d CGM-GMI wijken af — mogelijke oorzaken zijn levensduur van rode bloedcellen, "
        "ijzertekort, bloedarmoede of acute glucoseschommelingen."
    ),
    "vs. prev lab: {dp}% ({dm} mmol/mol)": "t.o.v. vorig lab: {dp}% ({dm} mmol/mol)",
    "vs. Est. GMI ({g}%): {d}%": "t.o.v. geschatte GMI ({g}%): {d}%",
    "Drawn on {d}": "Afgenomen op {d}",
    "Last lab: {n} days ago": "Laatste lab: {n} dagen geleden",
    "Drawn {d} · Current CGM Avg: {x}": "Afgenomen {d} · Huidig CGM-gem.: {x}",
    "{n}% active": "{n}% actief",
    "N/A ({n}% active)": "n.v.t. ({n}% actief)",
    "HbA1c (mmol/mol)": "HbA1c (mmol/mol)",
    "Lab Glucose (mmol/L)": "Lab-glucose (mmol/L)",
    "Note: 8.6 / 10.2 mmol/L bands reflect avg-glucose cutoffs.": "Let op: de banden 8,6 / 10,2 mmol/L zijn grenzen voor gemiddelde glucose.",
    "Venous draws may be fasting (4.4–7.2) or post-meal (<10.0).": "Veneuze afnames kunnen nuchter (4,4–7,2) of na de maaltijd (<10,0) zijn.",
    # Meal modal
    "Add Custom Meal": "Eigen maaltijd toevoegen",
    "Food": "Eten",
    "e.g. Oatmeal with banana": "bijv. havermout met banaan",
    "Carbs (grams)": "Koolhydraten (gram)",
    "e.g. 45": "bijv. 45",
    "Right now": "Nu meteen",
    "Cancel": "Annuleren",
    "Save Meal": "Maaltijd opslaan",
    "Saving meal...": "Maaltijd opslaan...",
    "Saved! Closest glucose: {x}": "Opgeslagen! Dichtstbijzijnde glucose: {x}",
    "Failed to save meal": "Maaltijd opslaan mislukt",
    "Error saving meal": "Fout bij opslaan van maaltijd",
    "Run 'python3 dashboard.py --serve' to save meals from the UI.": "Start 'python3 dashboard.py --serve' om maaltijden via de interface op te slaan.",
    "n/a": "n.v.t.",
}
