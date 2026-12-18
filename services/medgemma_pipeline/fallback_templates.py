from __future__ import annotations

from medgemma_pipeline.schemas import ART50_DISCLOSURE, OVERRELIANCE_REMINDER, MedGemmaBriefRequest

PROVENANCE_TAG_FALLBACK = "DETERMINISTIC_TEMPLATE_FALLBACK"


def render_brief(request: MedGemmaBriefRequest, reason: str) -> dict[str, str]:
    """Deterministic bilingual fallback that never invokes a model."""
    locale_lead = "Bangla" if request.locale == "bn" else "English"
    en = (
        "Restlessness is within the non-urgent wellness band. "
        f"The Stage 1 CUSUM is {request.cusum_value:.2f} and the standardized residual is "
        f"{request.z_score:.2f}. No emergency action is indicated; continue routine care and "
        "share this context at the next scheduled consultation."
    )
    bn = (
        "অস্থিরতার ধারা জরুরি নয়; এটি সাধারণ সুস্থতা পর্যবেক্ষণের আওতায়। "
        "পরবর্তী নির্ধারিত পরামর্শে এই তথ্য উপস্থাপন করুন। "
        "জরুরি মনে হলে স্থানীয় জরুরি সেবায় যোগাযোগ করুন।"
    )
    return {
        "summary_en": f"{en} [{ART50_DISCLOSURE}] Template fallback: {reason}.",
        "summary_bn": f"{bn} [এই বার্তা স্বয়ংক্রিয়ভাবে তৈরি; রোগ নির্ণয় নয়।] ({locale_lead})",
        "overreliance_reminder": OVERRELIANCE_REMINDER,
    }
