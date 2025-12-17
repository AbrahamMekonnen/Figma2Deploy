import { useState } from 'react'
import './App.css'

function App() {
  const [figmaUrl, setFigmaUrl] = useState('')
  const [error, setError] = useState('')

  const isValidFigmaUrl = (url) => {
    try {
      const parsed = new URL(url)
      return (
        parsed.hostname.includes('figma.com') &&
        (parsed.pathname.startsWith('/file/') ||
          parsed.pathname.startsWith('/design/'))
      )
    } catch {
      return false
    }
  }

  const handleSubmit = (e) => {
    e.preventDefault()

    if (!figmaUrl.trim()) {
      setError('Please paste a Figma link.')
      return
    }

    if (!isValidFigmaUrl(figmaUrl)) {
      setError('That does not look like a valid Figma file link.')
      return
    }

    setError('')
    console.log('Submitting:', figmaUrl)
    // TODO: send to backend
  }

  return (
    <div className="app">
      <button className="login-btn">Sign In</button>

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
