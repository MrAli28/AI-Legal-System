#!/usr/bin/env python3
"""
RAG Pipeline Diagnostic Tool - Debug and optimize document retrieval.
Tests chunking, embedding, retrieval, and scoring for legal documents.
"""

import json
import sys
from pathlib import Path

# Add parent directory to path to import server functions
sys.path.insert(0, str(Path(__file__).parent))

try:
    from server import (
        _tokenize, _expand_query_terms, _retrieve, _chunk_text,
        _get_store, _start_store_build_if_needed, _store_ready
    )
except ImportError as e:
    print(f"❌ Error importing server module: {e}")
    print("Make sure you're running this from the workspace directory.")
    sys.exit(1)

import time


def test_chunking():
    """Test document chunking strategy."""
    print("\n" + "="*80)
    print("🔍 TEST 1: Document Chunking Strategy")
    print("="*80)
    
    sample_text = """
    Section 41 of the Code of Criminal Procedure deals with arrest by police without warrant. 
    According to this section, any police officer may, without an order from a Magistrate and without a warrant, 
    arrest any person who, on reasonable grounds, he believes has committed an offence punishable with imprisonment 
    for a term of which the minimum is not less than three years or an offence against the State. 
    The person arrested shall be informed of the grounds of arrest. In case of arrest without warrant, 
    the police must follow the provisions of section 50 which deals with the information about arrest and the right 
    to inform a friend or relative. The arrested person has the right to know why they are being arrested.
    """
    
    print(f"\nOriginal text length: {len(sample_text)} characters")
    chunks = _chunk_text(sample_text, max_chars=800, overlap=200)
    
    print(f"Total chunks created: {len(chunks)}")
    for i, chunk in enumerate(chunks, 1):
        print(f"\n  Chunk {i} ({len(chunk)} chars):")
        print(f"    {chunk[:100]}...")
    
    return len(chunks) > 0


def test_tokenization():
    """Test tokenization for Urdu/English queries."""
    print("\n" + "="*80)
    print("🔍 TEST 2: Tokenization")
    print("="*80)
    
    test_queries = [
        "What are arrest procedures in Pakistan?",
        "کیا ایک شخص کو بغیر وارنٹ کے گرفتار کیا جا سکتا ہے؟",
        "Arrest ke baare mein Pakistani qanoon mein kya likha hai?",
        "bail conditions according to constitution",
        "عدالت کی طرف سے ضمانت کی شرائط",
    ]
    
    for query in test_queries:
        tokens = _tokenize(query)
        print(f"\n  Query: '{query[:50]}...'")
        print(f"  Tokens ({len(tokens)}): {list(tokens)[:8]}")  # Show first 8 tokens
    
    return True


def test_query_expansion():
    """Test query term expansion."""
    print("\n" + "="*80)
    print("🔍 TEST 3: Query Term Expansion (Synonym Matching)")
    print("="*80)
    
    test_queries = [
        "arrest warrant detention",
        "bail release bond",
        "گرفتار حراست",
        "قانون دفعہ",
    ]
    
    for query in test_queries:
        tokens = _tokenize(query)
        expanded = _expand_query_terms(tokens)
        print(f"\n  Original: {tokens}")
        print(f"  Expanded ({len(expanded)} terms): {list(expanded)[:10]}")
    
    return True


def test_retrieval(wait_for_index=True):
    """Test document retrieval."""
    print("\n" + "="*80)
    print("🔍 TEST 4: Document Retrieval")
    print("="*80)
    
    # Wait for store to build
    if wait_for_index:
        print("\n⏳ Waiting for document index to build...")
        _start_store_build_if_needed()
        
        # Wait with timeout
        if not _store_ready.wait(timeout=30):
            print("⚠️  Warning: Document index still building, using partial results...")
        else:
            print("✅ Document index ready")
        time.sleep(1)
    
    test_queries = [
        ("What are arrest rights?", "en"),
        ("کیا ایک شخص کو بغیر وارنٹ کے گرفتار کیا جا سکتا ہے؟", "ur"),
        ("Bail ke baare mein batayein", "roman_ur"),
        ("Section 41 of code of criminal procedure", "en"),
        ("Pakistani penal code aur arrest ke baare mein", "roman_ur"),
    ]
    
    for query, lang in test_queries:
        print(f"\n  Query: '{query[:50]}...' (Language: {lang})")
        results = _retrieve(query, k=3, block=True, timeout=5)
        
        if results:
            print(f"  ✅ Found {len(results)} relevant documents")
            for i, chunk in enumerate(results[:2], 1):
                preview = chunk.text[:80].replace('\n', ' ')
                print(f"    {i}. [{chunk.source} p.{chunk.page}] {preview}...")
        else:
            print(f"  ❌ No relevant documents found")
    
    return True


def get_store_statistics():
    """Get statistics about indexed documents."""
    print("\n" + "="*80)
    print("📊 DOCUMENT INDEX STATISTICS")
    print("="*80)
    
    _start_store_build_if_needed()
    
    print("\n⏳ Waiting for index to build...")
    if _store_ready.wait(timeout=30):
        print("✅ Index ready")
    else:
        print("⚠️  Index still building...")
    
    from server import _get_store
    store = _get_store(block=True, timeout=5)
    
    if store:
        print(f"\n✅ Total chunks indexed: {len(store)}")
        
        # Statistics by source
        sources = {}
        for chunk in store:
            if chunk.source not in sources:
                sources[chunk.source] = {"count": 0, "chars": 0}
            sources[chunk.source]["count"] += 1
            sources[chunk.source]["chars"] += len(chunk.text)
        
        print(f"\nBy Source Document:")
        for source, stats in sorted(sources.items(), key=lambda x: x[1]["count"], reverse=True):
            print(f"  • {source}: {stats['count']} chunks, {stats['chars']:,} characters")
        
        # Token statistics
        unique_tokens = set()
        for chunk in store:
            unique_tokens.update(chunk.tokens)
        
        print(f"\n✅ Unique tokens indexed: {len(unique_tokens):,}")
    else:
        print("\n❌ No chunks found in index")
    
    return True


def main():
    """Run all diagnostic tests."""
    print("\n" + "🔧 "*20)
    print("RAG PIPELINE DIAGNOSTIC TOOL")
    print("="*80)
    print(f"Workspace: {Path.cwd()}")
    print(f"Started: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    
    results = {}
    
    # Run tests
    try:
        results["Chunking"] = test_chunking()
        results["Tokenization"] = test_tokenization()
        results["Query Expansion"] = test_query_expansion()
        results["Store Statistics"] = get_store_statistics()
        results["Retrieval"] = test_retrieval(wait_for_index=True)
    except Exception as e:
        print(f"\n❌ Test failed: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Summary
    print("\n" + "="*80)
    print("📋 TEST SUMMARY")
    print("="*80)
    for test_name, passed in results.items():
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"  {test_name}: {status}")
    
    all_passed = all(results.values())
    if all_passed:
        print("\n✅ All diagnostic tests passed!")
    else:
        print("\n⚠️  Some tests failed. Check output above for details.")
    
    print("\n💡 Next Steps:")
    print("  1. Start the server: python server.py")
    print("  2. Send test queries via HTTP")
    print("  3. Check server_debug.log for detailed retrieval logs")
    print("  4. Adjust RAG parameters if needed")
    
    return all_passed


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
