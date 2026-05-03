const fileInput = document.getElementById('file');
const uploadBtn = document.getElementById('uploadBtn');
const bar = document.getElementById('bar');
const status = document.getElementById('status');
const resultArea = document.getElementById('result');
const langInput = document.getElementById('lang');
const downloadLink = document.getElementById('downloadLink');

const API_BASE = window.location.origin;

uploadBtn.addEventListener('click', async () => {
  const file = fileInput.files && fileInput.files[0];
  if (!file) {
    alert('Please choose an audio file.');
    return;
  }

  status.textContent = 'Uploading...';
  bar.style.width = '0%';

  const fd = new FormData();
  fd.append('file', file);
  const lang = (langInput.value || '').trim();
  if (lang) fd.append('language', lang);

  try {
    // Start transcription (async mode)
    const r = await fetch(`${API_BASE}/transcribe`, { method: 'POST', body: fd });
    const j = await r.json();
    if (!j.job_id) throw new Error('No job id returned');

    status.textContent = 'Started, job: ' + j.job_id;

    // Poll status every 2s
    const jobId = j.job_id;
    const poll = setInterval(async () => {
      try {
        const s = await fetch(`${API_BASE}/transcribe/status/${jobId}`);
        const st = await s.json();
        bar.style.width = (st.progress || 0) + '%';
        status.textContent = `Status: ${st.status} — ${st.progress || 0}%`;
        if (st.status === 'done') {
          clearInterval(poll);
          status.textContent = 'Done';
          // fetch result file
          const res = await fetch(`${API_BASE}/transcribe/result/${jobId}`);
          if (res.status === 200) {
            const text = await res.text();
            resultArea.value = text;
            // show download link
            downloadLink.style.display = 'inline-block';
            downloadLink.href = `${API_BASE}/download/${st.transcript_file}`;
            downloadLink.textContent = 'Download transcript';
          } else {
            const json = await res.json().catch(() => ({}));
            resultArea.value = json.text || 'Unable to fetch transcript';
          }
        } else if (st.status === 'error') {
          clearInterval(poll);
          status.textContent = 'Error: ' + (st.error || 'Unknown');
        }
      } catch (err) {
        console.error(err);
        clearInterval(poll);
        status.textContent = 'Polling error';
      }
    }, 2000);
  } catch (err) {
    console.error(err);
    status.textContent = 'Upload failed';
  }
});
