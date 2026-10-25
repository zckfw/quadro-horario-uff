import '@fontsource-variable/inter';
import '@fullcalendar/react/skeleton.css';
import '@fullcalendar/react/themes/monarch/theme.css';
import '@fullcalendar/react/themes/monarch/palettes/green.css';
import { createRoot } from 'react-dom/client';
import App from './App';
import './app.css';
import './calendar.css';
import './catalog.css';

createRoot(document.getElementById('root')!).render(<App />);
