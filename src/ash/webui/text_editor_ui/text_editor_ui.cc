// Copyright 2026 The Ember Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "ash/webui/text_editor_ui/text_editor_ui.h"

#include "ash/webui/common/trusted_types_util.h"
#include "ash/webui/grit/ash_text_editor_resources.h"
#include "ash/webui/grit/ash_text_editor_resources_map.h"
#include "components/content_settings/core/common/content_settings_types.h"
#include "content/public/browser/web_contents.h"
#include "content/public/browser/web_ui.h"
#include "content/public/browser/web_ui_data_source.h"
#include "ui/webui/webui_allowlist.h"
#include "url/gurl.h"
#include "url/origin.h"

namespace ash {

TextEditorUI::TextEditorUI(content::WebUI* web_ui)
    : ui::MojoWebUIController(web_ui) {
  auto* context = web_ui->GetWebContents()->GetBrowserContext();
  auto* source =
      content::WebUIDataSource::CreateAndAdd(context, kChromeUITextEditorHost);
  source->AddResourcePaths(kAshTextEditorResources);
  source->SetDefaultResource(IDR_ASH_TEXT_EDITOR_INDEX_HTML);
  EnableTrustedTypesCSP(source);

  WebUIAllowlist::GetOrCreate(context)->RegisterAutoGrantedPermissions(
      url::Origin::Create(GURL(kChromeUITextEditorURL)),
      {
          ContentSettingsType::COOKIES,
          ContentSettingsType::FILE_SYSTEM_READ_GUARD,
          ContentSettingsType::FILE_SYSTEM_WRITE_GUARD,
          ContentSettingsType::JAVASCRIPT,
      });
}

TextEditorUI::~TextEditorUI() = default;

WEB_UI_CONTROLLER_TYPE_IMPL(TextEditorUI)

}  // namespace ash
