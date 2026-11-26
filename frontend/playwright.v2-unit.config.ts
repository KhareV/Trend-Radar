import "./playwright.runtime";
import { defineConfig } from "@playwright/test";
export default defineConfig({ testDir: "./tests/v2", workers: 1, reporter: "list" });
