from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_RULES_PATH = Path(__file__).resolve().parent / "rules" / "safety_rules.yaml"

URGENCY_RANK = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
_CLAUSE_SPLIT_RE = re.compile(r"[.,;!?/\n]+|\b(?:but|however|except|lekin|magar|par|kaani|kani|लेकिन|मगर|కానీ)\b", re.IGNORECASE)


@dataclass(frozen=True)
class SafetyRule:
    rule_id: str
    name: str
    urgency: str
    patterns: tuple[str, ...]
    context_amplifiers: tuple[str, ...] = ()


@dataclass
class SafetyEvaluation:
    triggered: bool
    rule_id: str | None = None
    rule_name: str | None = None
    matched_symptoms: list[str] = field(default_factory=list)
    urgency: str = "LOW"
    trigger_type: str = "none"
    llm_risk_label: str = "LOW"
    llm_risk_score: float = 0.0
    fixed_response: str | None = None
    review_status: str = "needs clinical review"


class RedFlagSafetyEngine:
    """Deterministic YAML safety engine running BEFORE any LLM reasoning."""

    def __init__(self, rules_path: Path | str = DEFAULT_RULES_PATH) -> None:
        self.rules_path = Path(rules_path)
        raw = yaml.safe_load(self.rules_path.read_text(encoding="utf-8"))
        self.review_status: str = raw["metadata"]["review_status"]
        self.fixed_responses: dict[str, str] = raw["fixed_responses"]
        neg_groups: dict[str, list[str]] = raw["negation_markers"]
        self.negations: tuple[str, ...] = tuple(
            marker.lower() for group in neg_groups.values() for marker in group
        )
        self.rules: list[SafetyRule] = [
            SafetyRule(
                rule_id=r["id"],
                name=r["name"],
                urgency=r["urgency"].upper(),
                patterns=tuple(p.lower() for p in r["patterns"]),
                context_amplifiers=tuple(a.lower() for a in r.get("context_amplifiers", [])),
            )
            for r in raw["rules"]
        ]

    def fixed_line_for_language(self, language: str) -> str:
        lang = (language or "en").lower()
        if lang in self.fixed_responses:
            return self.fixed_responses[lang]
        if "hinglish" in lang or "hindi-english" in lang:
            return self.fixed_responses["hinglish"]
        if lang.startswith("hi"):
            return self.fixed_responses["hi"]
        if lang.startswith("te"):
            return self.fixed_responses["te"]
        return self.fixed_responses["en"]

    def _is_clause_negated(self, clause: str, pattern: str) -> bool:
        idx = clause.find(pattern)
        if idx == -1:
            return False
        # Patterns that already include inherent absence/negation (e.g. "saans nahi aa", "ఊపిరి ఆడటం లేదు")
        # are positive emergency indicators, never negations of themselves.
        for neg in self.negations:
            if (neg in pattern) if not neg.isascii() else bool(re.search(rf"(?<!\w){re.escape(neg)}(?!\w)", pattern)):
                return False

        before = clause[max(0, idx - 26) : idx]
        after = clause[idx + len(pattern) : min(len(clause), idx + len(pattern) + 18)]
        # Stop post-window at conjunctions ("and", "aur", "और") or persistence verbs ("stop", "ruk", "रुक")
        after_head = re.split(r"\b(?:and|aur|or|stop|stopping|ruk|aag)\b|और|మరియు|రुक", after, maxsplit=1)[0]
        window = f" {before} {after_head} "
        for neg in self.negations:
            if neg.isascii():
                if re.search(rf"(?<!\w){re.escape(neg)}(?!\w)", window):
                    return True
            else:
                if neg in window:
                    return True
        return False

    def evaluate_utterance(self, utterance: str, language: str = "en") -> SafetyEvaluation:
        """Evaluate caller utterance deterministically before LLM execution."""
        if not utterance or not utterance.strip():
            return SafetyEvaluation(triggered=False, review_status=self.review_status)

        normalized = re.sub(r"\s+", " ", utterance.strip().lower())
        clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(normalized) if c.strip()]
        if not clauses:
            clauses = [normalized]

        for rule in self.rules:
            matched: list[str] = []
            for clause in clauses:
                for pat in rule.patterns:
                    if pat in clause and not self._is_clause_negated(clause, pat):
                        matched.append(pat)
                        for amp in rule.context_amplifiers:
                            if amp in normalized and not self._is_clause_negated(clause, amp):
                                matched.append(amp)
                        break
                if matched:
                    break

            if matched:
                deduped = list(dict.fromkeys(matched))
                return SafetyEvaluation(
                    triggered=True,
                    rule_id=rule.rule_id,
                    rule_name=rule.name,
                    matched_symptoms=deduped,
                    urgency=rule.urgency,
                    trigger_type="Rule engine match (deterministic)",
                    llm_risk_label=rule.urgency,
                    llm_risk_score=0.95 if rule.urgency == "HIGH" else 0.75,
                    fixed_response=self.fixed_line_for_language(language),
                    review_status=self.review_status,
                )

        return SafetyEvaluation(triggered=False, review_status=self.review_status)

    def combine_with_llm_risk(
        self,
        det_eval: SafetyEvaluation,
        *,
        llm_risk_label: str,
        llm_risk_score: float,
        llm_unsure: bool = False,
        llm_reason: str = "",
        language: str = "en",
    ) -> SafetyEvaluation:
        """
        Secondary LLM risk hook: can ONLY raise urgency, NEVER lower it.
        If deterministic match occurred, preserve deterministic escalation and raise score if higher.
        If LLM signals HIGH or unsure emergency, escalate safely.
        """
        norm_label = llm_risk_label.upper() if llm_risk_label.upper() in URGENCY_RANK else "LOW"
        if det_eval.triggered:
            raised_rank = max(URGENCY_RANK.get(det_eval.urgency, 2), URGENCY_RANK.get(norm_label, 0))
            final_label = next(k for k, v in URGENCY_RANK.items() if v == raised_rank)
            det_eval.urgency = final_label
            det_eval.llm_risk_label = final_label
            det_eval.llm_risk_score = max(det_eval.llm_risk_score, float(llm_risk_score))
            return det_eval

        if norm_label == "HIGH" or llm_unsure or llm_risk_score >= 0.75:
            return SafetyEvaluation(
                triggered=True,
                rule_id=None,
                rule_name="LLM clinical risk escalation",
                matched_symptoms=[llm_reason or "Ambiguous urgent symptoms"],
                urgency="HIGH",
                trigger_type="LLM risk escalation (unsure/high)",
                llm_risk_label="HIGH",
                llm_risk_score=max(0.75, float(llm_risk_score)),
                fixed_response=self.fixed_line_for_language(language),
                review_status=self.review_status,
            )

        return SafetyEvaluation(
            triggered=False,
            urgency=norm_label,
            llm_risk_label=norm_label,
            llm_risk_score=float(llm_risk_score),
            review_status=self.review_status,
        )
