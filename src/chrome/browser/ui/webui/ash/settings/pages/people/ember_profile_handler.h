#ifndef CHROME_BROWSER_UI_WEBUI_ASH_SETTINGS_PAGES_PEOPLE_EMBER_PROFILE_HANDLER_H_
#define CHROME_BROWSER_UI_WEBUI_ASH_SETTINGS_PAGES_PEOPLE_EMBER_PROFILE_HANDLER_H_

#include <optional>

#include "base/memory/weak_ptr.h"
#include "base/values.h"
#include "content/public/browser/web_ui_message_handler.h"

namespace content {
class WebUIDataSource;
}

namespace ash::settings {

// Connects the Ember profile card to the session's Linux helper.
class EmberProfileHandler : public content::WebUIMessageHandler {
 public:
  EmberProfileHandler();
  ~EmberProfileHandler() override;

  // Serves the profile pictures at ember-avatars/<index>.png.
  static void AddPictures(content::WebUIDataSource* source);

  // content::WebUIMessageHandler:
  void RegisterMessages() override;
  void OnJavascriptDisallowed() override;

 private:
  void HandleGet(const base::ListValue& args);
  void HandleSet(const base::ListValue& args);
  void OnProfile(base::Value callback_id, std::optional<base::DictValue> state);

  base::WeakPtrFactory<EmberProfileHandler> weak_factory_{this};
};

}  // namespace ash::settings

#endif
