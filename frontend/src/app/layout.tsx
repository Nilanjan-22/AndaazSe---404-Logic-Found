import type { Metadata } from "next";
import Link from "next/link";
import { Fraunces, Plus_Jakarta_Sans } from "next/font/google";
import { CookingPot, Sparkles } from "lucide-react";
import "./globals.css";

const serif = Fraunces({
  subsets: ["latin"],
  style: ["normal", "italic"],
  variable: "--fraunces",
});
const sans = Plus_Jakarta_Sans({ subsets: ["latin"], variable: "--jakarta" });

export const metadata: Metadata = {
  title: "Andaaz Se | Family Recipe Decoder",
  description:
    "Turn Hinglish kitchen videos into measured recipes and visual cooking cues.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={serif.variable + " " + sans.variable}>
      <body>
        <header>
          <div className="wrap flex items-center justify-between gap-4">
            <Link href="/" className="brand">
              <CookingPot size={32} />
              Andaaz Se
            </Link>
            <span className="powered">
              <Sparkles size={15} />
              Powered by AWS Strands &amp; Bedrock Nova Pro
            </span>
          </div>
        </header>
        {children}
      </body>
    </html>
  );
}
