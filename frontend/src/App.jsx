import { useState, useEffect } from 'react'
import './App.css'

function App() {
  const [figmaUrl, setFigmaUrl] = useState('')
  const [error, setError] = useState('')
  const [isGenerating, setIsGenerating] = useState(false)
  const [fileData, setFileData] = useState(null)
  const [theme, setTheme] = useState(localStorage.getItem('theme') || 'system')

  // Theme Logic
  useEffect(() => {
    const root = window.document.documentElement;
    const applyTheme = (t) => {
      if (t === 'dark' || (t === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches)) {
        root.classList.add('dark');
      } else {
        root.classList.remove('dark');
      }
    };
    applyTheme(theme);
    localStorage.setItem('theme', theme);
  }, [theme]);

  const isValidFigmaUrl = (url) => {
    try {
      const parsed = new URL(url)
      return (
        parsed.hostname.includes('figma.com') &&
        (parsed.pathname.startsWith('/file/') || parsed.pathname.startsWith('/design/'))
      )
    } catch { return false }
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!figmaUrl.trim()) { setError('Please paste a Figma link.'); return; }
    if (!isValidFigmaUrl(figmaUrl)) { setError('That does not look like a valid Figma link.'); return; }
    
    setError('');
    setFileData(null);
    setIsGenerating(true);

    try {
      const response = await fetch('http://127.0.0.1:8000/generate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: figmaUrl }),
      });

      const data = await response.json();

      if (response.ok) {
        setFileData(data); // Stores {status, file_name, file_key}
      } else {
        setError(data.detail || 'Backend error occurred.');
      }
    } catch (err) {
      setError('Connection failed. Is the Python backend running on port 8000?');
    } finally {
      setIsGenerating(false);
    }
  }

  return (
    <div className="app">
      <header className="header">
        <div className="theme-controls">
          <button onClick={() => setTheme('light')} className={`theme-btn ${theme === 'light' ? 'active' : ''}`}>☀️</button>
          <button onClick={() => setTheme('dark')} className={`theme-btn ${theme === 'dark' ? 'active' : ''}`}>🌙</button>
          <button onClick={() => setTheme('system')} className={`theme-btn ${theme === 'system' ? 'active' : ''}`}>💻</button>
        </div>
        <div className="auth-group">
          <button className="login-btn">Sign In</button>
          <button className="signup-btn">Sign Up</button>
        </div>
      </header>

      <div className="content">
        <h1 className="logo">Figma2<span>Deploy</span></h1>
        <p className="tagline">Paste a Figma link. Get a live website.</p>

        <form className="form-container" onSubmit={handleSubmit}>
          <input
            type="text"
            className={`url-input ${error ? 'input-error' : ''}`}
            placeholder="https://figma.com/design/..."
            value={figmaUrl}
            onChange={(e) => {
              setFigmaUrl(e.target.value)
              if (error) setError('')
            }}
          />
          <div className={`error-message ${error ? 'visible' : ''}`}>{error || ' '}</div>
          
          <button type="submit" className="generate-btn" disabled={isGenerating}>
            {isGenerating ? 'AI Agents interpreting...' : 'Generate Website'}
          </button>
        </form>

        {fileData && (
          <div className="success-message" style={{ marginTop: '20px', color: '#10b981' }}>
            ✅ Successfully connected to: <strong>{fileData.file_name}</strong>
          </div>
        )}

        <div className="powered-by">
          <span className="dot"></span> Powered by AI agents
        </div>
      </div>
    </div>
  )
}

export default App;