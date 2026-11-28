import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "CryptoSense · BTC dashboard",
  description: "Model signal, price, sentiment and backtest for BTC/USD",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
