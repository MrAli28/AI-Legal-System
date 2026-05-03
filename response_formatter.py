"""
Response Formatter - Makes Legal AI answers friendly, attractive, and engaging.
Enhances responses with formatting, structure, and Urdu-friendly improvements.
"""

import re
from typing import List, Tuple

def format_friendly_response(answer: str, language: str = "en") -> str:
    """
    Format response for better readability while preserving legal accuracy.
    Adds line breaks and structure for Urdu responses.
    """
    
    # Clean excess whitespace
    answer = re.sub(r'\n{3,}', '\n\n', answer.strip())
    
    # Add Urdu-friendly formatting
    if language == "ur":
        # Add visual breaks for Urdu text (easier to read)
        answer = answer.replace("۔", "۔\n")
        # Remove duplicate newlines
        answer = re.sub(r'\n{2,}', '\n\n', answer)
        # Add friendly greeting prefix for Urdu
        if not answer.startswith(("جی", "السلام", "معذرت", "شکریہ")):
            answer = "جی، میں آپ کی مدد کر سکتا ہوں:\n\n" + answer
        return answer
    elif language == "roman_ur":
        # Roman Urdu formatting
        answer = answer.replace("۔", "۔\n")
        answer = re.sub(r'\n{2,}', '\n\n', answer)
        if not answer.startswith(("Jee", "Assalam", "Maafi", "Shukriya")):
            answer = "Jee, main aap ki madad kar sakta hoon:\n\n" + answer
        return answer
    else:
        return answer


def add_call_to_action(answer: str, language: str = "en") -> str:
    """Add helpful closing message encouraging follow-up questions."""
    
    cta_messages = {
        "ur": "\n\nاگر آپ چاہیں تو اپنا معاملہ/صورتِ حال (شہر، متعلقہ دفعہ/ایف آئی آر نمبر، اور واقعے کی مختصر تفصیل) بتا دیں تاکہ میں زیادہ درست رہنمائی کر سکوں۔",
        "roman_ur": "\n\n Agar aap ke koi aur sawaalaat hon to meherbani se poochin.",
        "en": "\n\nIf you have any further questions, please ask."
    }
    
    cta = cta_messages.get(language, cta_messages["en"])
    return answer + cta


def extract_key_points(answer: str, max_points: int = 3) -> List[str]:
    """Extract key legal points from answer for highlighting."""
    
    # Split by common separators and find substantive points
    sentences = re.split(r'[।|।\.!?]', answer)
    
    # Filter out short/empty sentences
    key_sentences = [
        s.strip() for s in sentences 
        if len(s.strip()) > 20 and not s.strip().startswith('•')
    ]
    
    return key_sentences[:max_points]


def format_with_citations(answer: str, citations: List[str], language: str = "en") -> str:
    """Add citation information in a friendly, language-appropriate way."""
    
    if not citations:
        return answer
    
    citation_text = {
        "ur": "\n\n📖 **حوالہ جات (آپ کے اپلوڈ کردہ دستاویزات سے):**",
        "roman_ur": "\n\n📖 **Hawala Jaat:**",
        "en": "\n\n📖 **Sources:**",
    }
    
    header = citation_text.get(language, citation_text["en"])
    
    # Format citations
    if isinstance(citations, list):
        formatted_citations = "\n".join([f"  • {c}" if isinstance(c, str) else f"  • {c.get('label', str(c))}" for c in citations])
    else:
        formatted_citations = str(citations)
    
    return answer + header + "\n" + formatted_citations


def get_encouragement_message(language: str = "en") -> str:
    """Warm welcome message for the user."""
    
    messages = {
        "ur": "السلام علیکم! آپ کے سوالات کا جواب دینے کے لیے تیار ہوں۔\n",
        "roman_ur": "Assalam-o-alaikum! Aap ke sawaalaat ka jawab dene ke liye tayyar hoon.\n",
        "en": "Hello! I'm ready to help answer your legal questions.\n"
    }
    
    return messages.get(language, messages["en"])


if __name__ == "__main__":
    # Test the formatter
    test_answer = """
    Section 41 of the Code of Criminal Procedure relates to arrest. 
    A police officer can arrest a person without warrant if they have reason to believe the person has committed a cognizable offense.
    The person must be informed of the grounds of arrest.
    They have the right to be treated with dignity and have access to a lawyer.
    """
    
    print("=== ENGLISH ===")
    print(format_friendly_response(test_answer, "en"))
    
    print("\n=== WITH ENCOURAGEMENT ===")
    print(get_encouragement_message("en"))
