import '@fontsource/barlow-condensed/700.css';
import '@fontsource/barlow-condensed/800-italic.css';
import '@fontsource/inter/400.css';
import '@fontsource/inter/600.css';
import './style.css';

export const metadata = {
  title: 'Roundlab · 街霸 6 AI 教练',
  description: '回看关键帧，制定训练计划，跟踪下一场对局的变化。',
};

export default function Layout({ children }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
