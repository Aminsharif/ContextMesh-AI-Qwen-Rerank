import type { Metadata } from "next";
import "./globals.css";
import { Inter } from "next/font/google";
import React from "react";
import { NuqsAdapter } from "nuqs/adapters/next/app";
import { AuthProvider } from "@/providers/Auth";
import { ThemeProvider } from "@/providers/Theme";
import AuthLayout from "./auth-layout";

const inter = Inter({
  subsets: ["latin"],
  preload: true,
  display: "swap",
});

export const metadata: Metadata = {
  title: "Knowledge AI",
  description: "Knowledge AI",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className={inter.className}>
        <NuqsAdapter>
          <AuthProvider>
            <ThemeProvider>
              <AuthLayout>{children}</AuthLayout>
            </ThemeProvider>
          </AuthProvider>
        </NuqsAdapter>
      </body>
    </html>
  );
}
