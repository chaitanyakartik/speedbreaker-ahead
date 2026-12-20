import { render } from 'preact';
import { App } from './app';
import './style.css';
import { initTheme } from './theme/theme';

initTheme(); // the stored theme on <html> before the first paint

render(<App />, document.getElementById('app')!);
