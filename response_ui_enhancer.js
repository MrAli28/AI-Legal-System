/**
 * UI Response Enhancer - Makes legal answers visually attractive and engaging
 * Enhances the chat UI with better styling, animations, and visual hierarchy
 */

// Add to app.js to enhance response display

function enhanceResponseDisplay(messageElement, role) {
  if (role !== 'assistant') return;

  // Add special styling class for assistant messages
  messageElement.classList.add('legal-response-enhanced');
  
  // Make emojis larger and more prominent
  const content = messageElement.querySelector('.message-content') || messageElement;
  
  // Convert emoji patterns to styled spans
  let html = content.innerHTML;
  
  // Replace emoji patterns with enhanced styling
  html = html.replace(/✨(.*?)✨/g, '<span class="emoji-highlight">✨ $1 ✨</span>');
  html = html.replace(/🚨\s+/g, '<span class="emoji-alert">🚨</span> ');
  html = html.replace(/📜\s+/g, '<span class="emoji-document">📜</span> ');
  html = html.replace(/⚖️\s+/g, '<span class="emoji-law">⚖️</span> ');
  html = html.replace(/✅\s+/g, '<span class="emoji-check">✅</span> ');
  html = html.replace(/⚠️\s+/g, '<span class="emoji-warning">⚠️</span> ');
  html = html.replace(/📋\s+/g, '<span class="emoji-form">📋</span> ');
  html = html.replace(/💰\s+/g, '<span class="emoji-money">💰</span> ');
  html = html.replace(/👨‍⚖️\s+/g, '<span class="emoji-lawyer">👨‍⚖️</span> ');
  html = html.replace(/🔓\s+/g, '<span class="emoji-release">🔓</span> ');
  html = html.replace(/📚\s+/g, '<span class="emoji-books">📚</span> ');
  html = html.replace(/🎯\s+/g, '<span class="emoji-target">🎯</span> ');
  html = html.replace(/💡\s+/g, '<span class="emoji-tip">💡</span> ');
  html = html.replace(/✍️\s+/g, '<span class="emoji-write">✍️</span> ');
  html = html.replace(/📖\s+/g, '<span class="emoji-reading">📖</span> ');
  
  content.innerHTML = html;
  
  // Add fade-in animation
  messageElement.style.animation = 'fadeInUp 0.5s ease-out';
  
  // Highlight key legal sections
  highlightLegalSections(content);
  
  // Add interactivity for citations
  addCitationInteractivity(messageElement);
}

function highlightLegalSections(element) {
  const text = element.textContent;
  
  // Key legal terms to highlight
  const legalTerms = [
    'Section', 'Article', 'Chapter', 'Clause', 'Sub-section',
    'Court', 'Judge', 'Judiciary', 'Legal', 'Law',
    'Right', 'Rights', 'Entitled', 'Entitlement',
    'Arrest', 'Custody', 'Detention', 'Police', 'Warrant',
    'Crime', 'Offense', 'Guilty', 'Criminal',
    'Procedure', 'Process', 'Step', 'Requirement',
    'Penalty', 'Fine', 'Punishment', 'Sentence',
    'Lawyer', 'Advocate', 'Attorney', 'Counsel',
    'Bail', 'Bond', 'Release',
    'اردو', 'سیکشن', 'عدالت', 'قانون', 'حقوق'
  ];
  
  let html = element.innerHTML;
  
  legalTerms.forEach(term => {
    const regex = new RegExp(`\\b${term}\\b`, 'gi');
    html = html.replace(regex, (match) => {
      return `<span class="legal-term-highlight">${match}</span>`;
    });
  });
  
  element.innerHTML = html;
}

function addCitationInteractivity(messageElement) {
  const citationSection = messageElement.querySelector('em, i') || 
                          Array.from(messageElement.querySelectorAll('*')).find(el => 
                            el.textContent?.includes('Based on') || 
                            el.textContent?.includes('پر مبنی')
                          );
  
  if (citationSection) {
    citationSection.classList.add('citations-section');
    citationSection.style.cursor = 'pointer';
    
    citationSection.addEventListener('click', (e) => {
      citationSection.classList.toggle('expanded');
      const items = citationSection.querySelectorAll('li, div');
      items.forEach(item => {
        item.style.maxHeight = citationSection.classList.contains('expanded') ? '200px' : '0';
      });
    });
  }
}

function addResponseAnimation() {
  // Add fade-in animation keyframes if not already present
  if (!document.getElementById('response-animations')) {
    const style = document.createElement('style');
    style.id = 'response-animations';
    style.textContent = `
      @keyframes fadeInUp {
        from {
          opacity: 0;
          transform: translateY(20px);
        }
        to {
          opacity: 1;
          transform: translateY(0);
        }
      }
      
      @keyframes slideInRight {
        from {
          opacity: 0;
          transform: translateX(-20px);
        }
        to {
          opacity: 1;
          transform: translateX(0);
        }
      }
      
      .legal-response-enhanced {
        animation: slideInRight 0.4s ease-out;
        border-left: 4px solid #1E5D3F;
        padding-left: 16px;
      }
      
      .emoji-highlight {
        background: linear-gradient(135deg, #1E5D3F, #2d7a52);
        color: white;
        padding: 4px 8px;
        border-radius: 6px;
        font-weight: bold;
        display: inline-block;
        margin: 0 4px;
      }
      
      .emoji-alert, .emoji-warning {
        filter: drop-shadow(0 2px 4px rgba(255, 0, 0, 0.3));
      }
      
      .legal-term-highlight {
        background-color: #fff3cd;
        padding: 2px 4px;
        border-radius: 3px;
        font-weight: 600;
        color: #1E5D3F;
      }
      
      .citations-section {
        background-color: #f0f8f5;
        padding: 12px;
        border-radius: 8px;
        margin-top: 12px;
        border-left: 4px solid #1E5D3F;
      }
      
      .citations-section li {
        margin: 6px 0;
        transition: all 0.3s ease;
      }
      
      .citations-section:hover {
        background-color: #e8f5f1;
      }
      
      .message-content {
        line-height: 1.8;
        letter-spacing: 0.3px;
      }
      
      /* Urdu text styling */
      .urdu-text, [lang="ur"] {
        font-family: 'Segoe UI', 'Noto Sans Arabic', Arial, sans-serif;
        direction: rtl;
        text-align: right;
      }
      
      /* Roman Urdu styling */
      .roman-urdu {
        font-family: 'Segoe UI', 'Courier New', monospace;
        letter-spacing: 0.5px;
      }
      
      /* Engagement elements */
      .cta-section {
        background: linear-gradient(135deg, #1E5D3F 0%, #2d7a52 100%);
        color: white;
        padding: 16px;
        border-radius: 8px;
        margin-top: 16px;
        animation: pulse 2s infinite;
      }
      
      @keyframes pulse {
        0%, 100% { opacity: 1; }
        50% { opacity: 0.95; }
      }
      
      .cta-section ul {
        list-style: none;
        padding-left: 0;
      }
      
      .cta-section li {
        padding: 8px 0;
        border-bottom: 1px solid rgba(255, 255, 255, 0.2);
      }
      
      .cta-section li:last-child {
        border-bottom: none;
      }
    `;
    document.head.appendChild(style);
  }
}

// Call this when the script loads
document.addEventListener('DOMContentLoaded', addResponseAnimation);

// Export for use in app.js
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { enhanceResponseDisplay, highlightLegalSections, addResponseAnimation };
}
