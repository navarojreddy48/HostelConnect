import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.jsx'
import { installAuthenticatedFetch } from './utils/auth'

installAuthenticatedFetch();

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
