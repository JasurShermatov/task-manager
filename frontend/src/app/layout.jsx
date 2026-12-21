import "./globals.css";
import "./css/chat.css";
import "./css/boss.css";
import "./css/head.css";
import "./css/admin.css";
import "./css/group.css";
import "./css/cabinet.css";

export const metadata = { title: "Task Manager AI", description: "Vazifalar nazorati va AI yordamchi" };
export const viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }) {
  return (
    <html lang="uz">
      <body>{children}</body>
    </html>
  );
}
