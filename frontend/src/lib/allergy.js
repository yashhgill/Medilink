// Rule-based allergy check. Works offline; it does not replace clinical judgement.
const CLASSES = [
  { allergy: /penicillin|amoxicillin|ampicillin|augmentin|beta[- ]?lactam/i, drug: /penicillin|amoxicillin|ampicillin|cloxacillin|flucloxacillin|augmentin|amoxiclav|co-amoxiclav|piperacillin/i, label: "a penicillin" },
  { allergy: /cephalosporin|cefalexin|cephalexin|cefuroxime|ceftriaxone/i, drug: /cef|ceph/i, label: "a cephalosporin" },
  { allergy: /nsaid|ibuprofen|aspirin|diclofenac|mefenamic|naproxen/i, drug: /ibuprofen|aspirin|diclofenac|mefenamic|naproxen|ketoprofen|celecoxib|etoricoxib/i, label: "an NSAID" },
  { allergy: /sulfa|sulpha|sulfonamide|co-?trimoxazole|bactrim/i, drug: /sulfa|sulpha|sulfamethoxazole|co-?trimoxazole|bactrim/i, label: "a sulfonamide" },
  { allergy: /macrolide|erythromycin|azithromycin|clarithromycin/i, drug: /erythromycin|azithromycin|clarithromycin/i, label: "a macrolide" },
  { allergy: /tetracycline|doxycycline/i, drug: /tetracycline|doxycycline|minocycline/i, label: "a tetracycline" },
  { allergy: /codeine|morphine|opioid|tramadol/i, drug: /codeine|morphine|tramadol|dihydrocodeine/i, label: "an opioid" },
];

export function allergyConflicts(allergies, prescriptions) {
  const a = (allergies || "").trim();
  if (!a || /^(none|nil|nkda|tiada|-)$/i.test(a)) return [];
  const words = a.toLowerCase().split(/[,;/]+|\s+and\s+|\s+dan\s+/).map((w) => w.trim()).filter((w) => w.length >= 4);
  const out = [];
  for (const p of prescriptions || []) {
    const med = (p.medicine || "").trim();
    if (!med) continue;
    const cls = CLASSES.find((c) => c.allergy.test(a) && c.drug.test(med));
    if (cls) { out.push({ medicine: med, reason: `${med} is ${cls.label}` }); continue; }
    const hit = words.find((w) => med.toLowerCase().includes(w));
    if (hit) out.push({ medicine: med, reason: `${med} matches the recorded allergy "${hit}"` });
  }
  return out;
}
