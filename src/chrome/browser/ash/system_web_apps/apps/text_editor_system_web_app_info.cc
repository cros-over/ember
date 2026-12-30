// Copyright 2026 The Ember Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "chrome/browser/ash/system_web_apps/apps/text_editor_system_web_app_info.h"

#include <utility>

#include "ash/webui/grit/ash_text_editor_resources.h"
#include "ash/webui/text_editor_ui/url_constants.h"
#include "chrome/browser/ash/system_web_apps/apps/system_web_app_install_utils.h"
#include "chrome/browser/web_applications/mojom/user_display_mode.mojom.h"
#include "chrome/browser/web_applications/web_app_install_info.h"
#include "components/services/app_service/public/cpp/file_handler.h"
#include "third_party/blink/public/mojom/manifest/display_mode.mojom.h"
#include "url/gurl.h"

namespace {

// The extensions cover text files whose MIME type isn't text/*.
constexpr const char* kExtensions[] = {
    ".bash",  ".bat",   ".c",    ".cc",    ".cfg",        ".clj",   ".cmake",
    ".conf",  ".cpp",   ".cs",   ".css",   ".csv",        ".dart",  ".desktop",
    ".diff",  ".go",    ".h",    ".hpp",   ".htm",        ".html",  ".ini",
    ".java",  ".js",    ".json", ".jsx",   ".kt",         ".less",  ".list",
    ".log",   ".lua",   ".md",   ".mjs",   ".patch",      ".php",   ".pl",
    ".ps1",   ".py",    ".r",    ".rb",    ".rs",         ".rules", ".scss",
    ".sh",    ".sql",   ".srt",  ".svg",   ".swift",      ".tex",   ".toml",
    ".ts",    ".tsv",   ".tsx",  ".txt",   ".vim",        ".xml",   ".yaml",
    ".yml",   ".zsh",   ".service"};

}  // namespace

TextEditorSystemAppDelegate::TextEditorSystemAppDelegate(Profile* profile)
    : ash::SystemWebAppDelegate(ash::SystemWebAppType::TEXT_EDITOR,
                                "TextEditor",
                                GURL(ash::kChromeUITextEditorURL),
                                profile) {}

std::unique_ptr<web_app::WebAppInstallInfo>
TextEditorSystemAppDelegate::GetWebAppInfo() const {
  const GURL url(ash::kChromeUITextEditorURL);
  auto info = web_app::CreateSystemWebAppInstallInfoWithStartUrlAsIdentity(url);
  info->scope = url;
  info->title = u"Text";
  web_app::CreateIconInfoForSystemWebApp(
      info->start_url(),
      {{"app_icon_192.png", 192, IDR_ASH_TEXT_EDITOR_APP_ICON_192_PNG}}, *info);
  info->theme_color =
      web_app::GetDefaultBackgroundColor(/*use_dark_mode=*/false);
  info->dark_mode_theme_color =
      web_app::GetDefaultBackgroundColor(/*use_dark_mode=*/true);
  info->background_color = info->theme_color;
  info->dark_mode_background_color = info->dark_mode_theme_color;
  info->display_mode = blink::mojom::DisplayMode::kStandalone;
  info->user_display_mode = web_app::mojom::UserDisplayMode::kStandalone;

  apps::FileHandler handler;
  handler.action = url;
  handler.accept.resize(2);
  handler.accept[0].mime_type = "text/*";
  handler.accept[1].mime_type = "text/plain";
  for (const char* extension : kExtensions) {
    handler.accept[1].file_extensions.insert(extension);
  }
  info->file_handlers.push_back(std::move(handler));
  return info;
}

gfx::Size TextEditorSystemAppDelegate::GetMinimumWindowSize() const {
  return {400, 300};
}

bool TextEditorSystemAppDelegate::ShouldCaptureNavigations() const {
  return true;
}

bool TextEditorSystemAppDelegate::ShouldHandleFileOpenIntents() const {
  return true;
}
