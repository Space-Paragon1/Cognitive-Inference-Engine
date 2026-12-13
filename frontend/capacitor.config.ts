import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "com.cognitiveloadrouter.app",
  appName: "Cognitive Load Router",
  webDir: "dist",
  server: {
    // Use https scheme on Android so cookies and fetch behave like a real browser
    androidScheme: "https",
  },
  plugins: {
    LocalNotifications: {
      // The CLR mark in one colour (res/drawable/ic_stat_clr.xml), tinted with the brand's indigo.
      smallIcon: "ic_stat_clr",
      iconColor: "#6666cc",
    },
  },
};

export default config;
