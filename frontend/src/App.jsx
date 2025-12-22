import { useState, useEffect } from 'react'
import './App.css'

function App() {
  const [figmaUrl, setFigmaUrl] = useState('')
  const [error, setError] = useState('')
  // Theme state: 'light', 'dark', or 'system'
  const [theme, setTheme] = useState(localStorage.getItem('theme') || 'system')

  // Theme Logic: Monitors theme state and system preferences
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

    // Listener for system preference changes
    const mediaQuery = window.matchMedia('(prefers-color-scheme: dark)');
    const handleChange = () => { if (theme === 'system') applyTheme('system'); };
    mediaQuery.addEventListener('change', handleChange);
    return () => mediaQuery.removeEventListener('change', handleChange);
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
  if (!isValidFigmaUrl(figmaUrl)) { setError('That does not look like a valid Figma file link.'); return; }
  setError('');
  
  try {
    // Call your FastAPI backend
    const response = await fetch('http://localhost:8000/generate', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ url: figmaUrl })
    });
    
    const data = await response.json();
    
    if (response.ok) {
      console.log('Success!', data);
      alert(`✅ Success! Job ID: ${data.job_id}\nFile: ${data.file_name}\n${data.message}`);
    } else {
      setError(data.detail || 'Something went wrong');
    }
  } catch (error) {
    setError('Failed to connect to backend');
    console.error(error);
  }
}

  return (
    <div className="app">
      {/* HEADER SECTION */}
      <header className="header">
        <div className="theme-controls">
          <button 
            onClick={() => setTheme('light')} 
            className={`theme-btn ${theme === 'light' ? 'active' : ''}`}
            title="Light Mode"
          >☀️</button>
          <button 
            onClick={() => setTheme('dark')} 
            className={`theme-btn ${theme === 'dark' ? 'active' : ''}`}
            title="Dark Mode"
          >🌙</button>
          <button 
            onClick={() => setTheme('system')} 
            className={`theme-btn ${theme === 'system' ? 'active' : ''}`}
            title="System Preference"
          >💻</button>
        </div>

        <div className="auth-group">
          <button className="login-btn">Sign In</button>
          <button className="signup-btn">Sign Up</button>
        </div>
      </header>

      <div className="content">
        <h1 className="logo">
          Figma2<span>Deploy</span>
        </h1>
        <p className="tagline">Paste a Figma link. Get a live website.</p>

        <form className="form-container" onSubmit={handleSubmit}>
          <input
            type="text"
            className={`url-input ${error ? 'input-error' : ''}`}
            placeholder="https://figma.com/file/..."
            value={figmaUrl}
            onChange={(e) => {
              setFigmaUrl(e.target.value)
              if (error) setError('')
            }}
          />
          <div className={`error-message ${error ? 'visible' : ''}`}>
            {error || ' '}
          </div>
          <button type="submit" className="generate-btn">
            Generate Website
          </button>
        </form>

        <div className="powered-by">
          <span className="dot"></span>
          Powered by AI agents
        </div>
      </div>

      <footer className="footer">
        <a href="#">GitHub</a>
        <a href="#">How it works</a>
        <a href="#">About</a>
      </footer>
    </div>
  )
}

export default App