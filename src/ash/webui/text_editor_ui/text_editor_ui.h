// Copyright 2026 The Ember Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#ifndef ASH_WEBUI_TEXT_EDITOR_UI_TEXT_EDITOR_UI_H_
#define ASH_WEBUI_TEXT_EDITOR_UI_TEXT_EDITOR_UI_H_

#include "ash/webui/system_apps/public/system_web_app_ui_config.h"
#include "ash/webui/text_editor_ui/url_constants.h"
#include "ui/webui/mojo_web_ui_controller.h"

namespace ash {

class TextEditorUI;

class TextEditorUIConfig : public SystemWebAppUIConfig<TextEditorUI> {
 public:
  TextEditorUIConfig()
      : SystemWebAppUIConfig(kChromeUITextEditorHost,
                             SystemWebAppType::TEXT_EDITOR) {}
};

// The WebUI for chrome://text-editor.
class TextEditorUI : public ui::MojoWebUIController {
 public:
  explicit TextEditorUI(content::WebUI* web_ui);
  TextEditorUI(const TextEditorUI&) = delete;
  TextEditorUI& operator=(const TextEditorUI&) = delete;
  ~TextEditorUI() override;

 private:
  WEB_UI_CONTROLLER_TYPE_DECL();
};

}  // namespace ash

#endif  // ASH_WEBUI_TEXT_EDITOR_UI_TEXT_EDITOR_UI_H_
