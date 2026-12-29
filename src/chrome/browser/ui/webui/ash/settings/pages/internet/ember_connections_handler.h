#ifndef CHROME_BROWSER_UI_WEBUI_ASH_SETTINGS_PAGES_INTERNET_EMBER_CONNECTIONS_HANDLER_H_
#define CHROME_BROWSER_UI_WEBUI_ASH_SETTINGS_PAGES_INTERNET_EMBER_CONNECTIONS_HANDLER_H_

#include <optional>

#include "base/memory/weak_ptr.h"
#include "base/values.h"
#include "content/public/browser/web_ui_message_handler.h"

namespace ash::settings {

// Connects the Ember network and Bluetooth pages to the session's Linux helper.
class EmberConnectionsHandler : public content::WebUIMessageHandler {
 public:
  EmberConnectionsHandler();
  ~EmberConnectionsHandler() override;

  // content::WebUIMessageHandler:
  void RegisterMessages() override;
  void OnJavascriptDisallowed() override;

 private:
  void HandleGet(const base::ListValue& args);
  void HandleSend(const base::ListValue& args);
  void HandleOpenEditor(const base::ListValue& args);
  void OnState(base::Value callback_id, std::optional<base::DictValue> state);

  base::WeakPtrFactory<EmberConnectionsHandler> weak_factory_{this};
};

}  // namespace ash::settings

#endif
