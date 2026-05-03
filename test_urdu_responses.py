#!/usr/bin/env python3
"""
Test script for Urdu Language Detection and Friendly Responses
Tests the Enhanced Legal AI Assistant's Urdu handling capabilities.
"""

import json
import urllib.request
import urllib.error
import time
import sys

def send_query(query: str, language: str = "auto") -> dict:
    """Send a query to the legal AI server and get the response."""
    
    payload = {
        "query": query,
        "language": language,
        "history": []
    }
    
    try:
        # Send POST request to server
        req = urllib.request.Request(
            "http://127.0.0.1:5510/api/query",
            data=json.dumps(payload).encode('utf-8'),
            headers={"Content-Type": "application/json"}
        )
        
        with urllib.request.urlopen(req, timeout=10) as response:
            result = json.loads(response.read().decode('utf-8'))
            return result
    except urllib.error.URLError as e:
        return {"error": f"Connection failed: {e}"}
    except json.JSONDecodeError as e:
        return {"error": f"Invalid JSON response: {e}"}
    except Exception as e:
        return {"error": f"Unexpected error: {e}"}


def test_urdu_detection_and_response():
    """Test Urdu language detection and friendly responses."""
    
    # Test queries in different languages
    test_cases = [
        {
            "query": "عام رفاہ کے لیے گرفتاری کے اصول کیا ہیں؟",
            "language": "ur",
            "description": "Urdu Script Query: Arrest principles for public welfare"
        },
        {
            "query": "Bailout ke bare mein Constitution of Pakistan kya kehta hai?",
            "language": "roman_ur",
            "description": "Roman Urdu Query: What does Constitution say about bailout?"
        },
        {
            "query": "What are the grounds for arrest under Pakistani law?",
            "language": "en",
            "description": "English Query: Arrest grounds"
        },
        {
            "query": "qanun ke mutabiq graftari ke asal usool kya hain?",
            "language": "roman_ur",
            "description": "Roman Urdu Query: What are the basic principles of arrest?"
        },
        {
            "query": "کیا ایک شخص کو بغیر وارنٹ کے گرفتار کیا جا سکتا ہے؟",
            "language": "ur",
            "description": "Urdu Query: Can a person be arrested without warrant?"
        }
    ]
    
    print("=" * 80)
    print("🔍 URDU LANGUAGE DETECTION & FRIENDLY RESPONSES TEST")
    print("=" * 80)
    print()
    
    for i, test_case in enumerate(test_cases, 1):
        print(f"\n{'=' * 80}")
        print(f"Test #{i}: {test_case['description']}")
        print(f"Query: {test_case['query']}")
        print(f"Requested Language: {test_case['language']}")
        print("-" * 80)
        
        response = send_query(test_case['query'], test_case['language'])
        
        if "error" in response:
            print(f"❌ ERROR: {response['error']}")
            print("\nNote: Make sure the server is running at http://127.0.0.1:5510")
            continue
        
        print(f"\n✅ Response Received:")
        print(f"Language Used: {response.get('language_used', 'N/A')}")
        print(f"Server Version: {response.get('server_version', 'N/A')}")
        print()
        
        answer = response.get('answer', '')
        print("📝 Main Answer:")
        print("-" * 80)
        print(answer)
        print("-" * 80)
        
        # Check if response is in the correct language/script
        if response.get('language_used') == 'ur':
            # Check for Urdu script characters
            urdu_chars_found = any(ord(c) >= 0x0600 and ord(c) <= 0x06FF for c in answer)
            if urdu_chars_found:
                print("✓ Response contains Urdu script characters")
            else:
                print("⚠ Warning: Response does not contain Urdu script characters")
        
        # Check for friendly tone indicators
        urdu_friendly_words = ['جی', 'میں', 'ہے', 'ہیں', 'کیا', 'کریں']
        roman_friendly_words = ['jee', 'main', 'hai', 'hain', 'aap', 'karein']
        english_friendly_words = ['help', 'sure', 'can', 'you', 'know']
        
        if response.get('language_used') == 'ur':
            friendly_count = sum(1 for word in urdu_friendly_words if word in answer)
            print(f"✓ Urdu friendly words found: {friendly_count}/{len(urdu_friendly_words)}")
        elif response.get('language_used') == 'roman_ur':
            friendly_count = sum(1 for word in roman_friendly_words if word.lower() in answer.lower())
            print(f"✓ Roman Urdu friendly words found: {friendly_count}/{len(roman_friendly_words)}")
        else:
            friendly_count = sum(1 for word in english_friendly_words if word.lower() in answer.lower())
            print(f"✓ English friendly words found: {friendly_count}/{len(english_friendly_words)}")
        
        # Check for citations
        citations = response.get('citations', [])
        if citations:
            print(f"\n📚 Citations ({len(citations)}):")
            for cite in citations[:3]:  # Show first 3
                if isinstance(cite, dict):
                    print(f"  • {cite.get('label', 'Unknown')}")
                else:
                    print(f"  • {cite}")
        else:
            print("\n📚 No citations found")
        
        print()
        time.sleep(1)  # Add delay between requests
    
    print("\n" + "=" * 80)
    print("✅ TEST COMPLETED")
    print("=" * 80)


if __name__ == "__main__":
    print("\n📌 Starting Urdu Response Test Suite...")
    print("Make sure the server is running first: python server.py")
    print()
    
    test_urdu_detection_and_response()
