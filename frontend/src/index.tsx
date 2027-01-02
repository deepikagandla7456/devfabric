import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import { registerOfflineWorker } from './registerOfflineWorker';

const rootElement = document.getElementById('root');
if (!rootElement) {
  throw new Error('Root element #root not found');
}

const root = ReactDOM.createRoot(rootElement);
root.render(<App />);

if (process.env.NODE_ENV === 'production') {
  registerOfflineWorker();
}
