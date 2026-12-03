import Reveal from 'reveal.js';
import Highlight from 'reveal.js/plugin/highlight/highlight.esm.js';
import Notes from 'reveal.js/plugin/notes/notes.esm.js';
import 'reveal.js/dist/reveal.css';
import './style.css';
import mermaid from 'mermaid';

mermaid.initialize({
  startOnLoad: false,
  theme: 'base',
  flowchart: {
    useMaxWidth: false,
    curve: 'basis',
    nodeSpacing: 280,
    rankSpacing: 44,
    padding: 18,
  },
  themeVariables: {
    fontFamily: '"Plus Jakarta Sans", -apple-system, BlinkMacSystemFont, sans-serif',
    fontSize: '18px',
    primaryColor: '#dbeafe',
    primaryTextColor: '#0f172a',
    primaryBorderColor: '#0284c7',
    lineColor: '#475569',
    secondaryColor: '#f1f5f9',
    tertiaryColor: '#ffffff',
    edgeLabelBackground: '#ffffff',
  },
});

const deck = new Reveal({
  hash: true,
  controls: false,
  progress: false,
  slideNumber: 'c/t',
  width: 1200,
  height: 700,
  margin: 0.06,
  center: false,
  transition: 'slide',
  plugins: [Highlight, Notes],
});

deck.initialize().then(async () => {
  await mermaid.run({ querySelector: '.mermaid' });
});
