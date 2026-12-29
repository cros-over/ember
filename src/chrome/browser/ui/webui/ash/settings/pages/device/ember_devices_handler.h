#ifndef CHROME_BROWSER_UI_WEBUI_ASH_SETTINGS_PAGES_DEVICE_EMBER_DEVICES_HANDLER_H_
#define CHROME_BROWSER_UI_WEBUI_ASH_SETTINGS_PAGES_DEVICE_EMBER_DEVICES_HANDLER_H_

#include <optional>

#include "base/memory/weak_ptr.h"
#include "base/values.h"
#include "content/public/browser/web_ui_message_handler.h"

namespace ash::settings {

// Connects the Ember device page to the session's Linux helper, and to the few
// device settings that Ash applies itself.
class EmberDevicesHandler : public content::WebUIMessageHandler {
 public:
  EmberDevicesHandler();
  ~EmberDevicesHandler() override;

  // content::WebUIMessageHandler:
  void RegisterMessages() override;
  void OnJavascriptDisallowed() override;

 private:
  void HandleGet(const base::ListValue& args);
  void HandleSend(const base::ListValue& args);
  void HandleSetZoom(const base::ListValue& args);
  void HandleSetNightLight(const base::ListValue& args);
  void OnState(base::Value callback_id, std::optional<base::DictValue> state);

  base::WeakPtrFactory<EmberDevicesHandler> weak_factory_{this};
};

}  // namespace ash::settings

#endif
