#!/usr/bin/env python3
"""
Quick test script to verify response enhancement is working
"""

import json
import sys
from pathlib import Path

# Add current directory to path
sys.path.insert(0, str(Path(__file__).parent))

try:
    from response_formatter import (
        format_friendly_response,
        add_call_to_action,
        get_encouragement_message,
        format_with_citations
    )
    print("✅ Response formatter imported successfully!\n")
except ImportError as e:
    print(f"❌ Failed to import response formatter: {e}")
    sys.exit(1)

# Test data
test_questions = {
    "en": {
        "question": "What is Section 41 of CrPC?",
        "answer": """Section 41 of the Code of Criminal Procedure relates to arrest without warrant.
        A police officer can arrest a person without a warrant if they have reason to believe the person has committed a cognizable offense.
        The person must be informed of the grounds of arrest and has the right to be treated with dignity.""",
        "citations": ["Code of Criminal Procedure", "Pakistan Penal Code"]
    },
    "ur": {
        "question": "CrPC کی سیکشن 41 کیا ہے؟",
        "answer": """سی آر پی سی کی سیکشن 41 وارنٹ کے بغیر گرفتاری سے متعلق ہے۔
        پولیس افسر بغیر وارنٹ کے کسی شخص کو گرفتار کر سکتا ہے اگر اسے یقین ہو کہ یہ شخص قابل شناخت جرم میں ملوث ہے۔
        شخص کو گرفتاری کی بنیاد بتائی جانی چاہیے اور اسے وقار کے ساتھ سلوک کا حق ہے۔""",
        "citations": ["سی آر پی سی", "پاکستان پینل کوڈ"]
    },
    "roman_ur": {
        "question": "CrPC ki section 41 kya hai?",
        "answer": """CrPC ki section 41 warrant ke baghair giraftar se mutaliq hai.
        Police afsar bina warrant ke kisi shakhs ko giraftar kar sakta hai agar use yaqeen ho ke yeh shakhs qabil-e-shanadkht jurm mein mulawwiz hai.
        Shakhs ko giraftar ki bania batayi jaani chahye aur use waqar ke saath suluk ka haq hai.""",
        "citations": ["CrPC", "Pakistan Penal Code"]
    }
}

def test_language(lang_code):
    """Test enhancement for a specific language"""
    test = test_questions[lang_code]
    
    print(f"\n{'='*60}")
    print(f"Testing: {lang_code.upper()}")
    print(f"{'='*60}\n")
    
    print(f"📝 Question: {test['question']}\n")
    print(f"📄 Raw Answer:\n{test['answer']}\n")
    
    # Apply formatting
    encouragement = get_encouragement_message(lang_code)
    formatted = format_friendly_response(test['answer'], lang_code)
    with_cta = add_call_to_action(formatted, lang_code)
    with_citations = format_with_citations(with_cta, test['citations'], lang_code)
    
    # Add encouragement
    if encouragement:
        final_answer = encouragement + "\n\n" + with_citations
    else:
        final_answer = with_citations
    
    print(f"✨ Enhanced Answer:\n")
    print(final_answer)
    print(f"\n{'─'*60}\n")
    
    return final_answer

def main():
    print("\n" + "="*60)
    print("🎯 Legal AI Response Enhancement Test")
    print("="*60 + "\n")
    
    results = {}
    
    # Test all languages
    for lang in ["en", "ur", "roman_ur"]:
        try:
            results[lang] = test_language(lang)
            print(f"✅ {lang.upper()} test passed!")
        except Exception as e:
            print(f"❌ {lang.upper()} test failed: {e}")
            import traceback
            traceback.print_exc()
    
    # Save results
    output_file = Path(__file__).parent / "enhancement_test_results.json"
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n✅ Test results saved to: {output_file}")
    
    print("\n" + "="*60)
    print("✨ Enhancement Test Complete! ✨")
    print("="*60)
    print("\nNext Steps:")
    print("1. Start the server: python server.py")
    print("2. Open http://127.0.0.1:5500 in your browser")
    print("3. Ask a legal question")
    print("4. Responses should now be enhanced with emojis and formatting!")
    print("\n")

if __name__ == "__main__":
    main()
