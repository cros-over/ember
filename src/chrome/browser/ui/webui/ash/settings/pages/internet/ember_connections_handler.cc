#include "chrome/browser/ui/webui/ash/settings/pages/internet/ember_connections_handler.h"

#include <string>
#include <utility>

#include "ash/system/unified/ember_controls.h"
#include "base/functional/bind.h"
#include "base/json/json_writer.h"
#include "base/task/thread_pool.h"
#include "content/public/browser/web_ui.h"

namespace ash::settings {

EmberConnectionsHandler::EmberConnectionsHandler() = default;
EmberConnectionsHandler::~EmberConnectionsHandler() = default;

void EmberConnectionsHandler::RegisterMessages() {
  web_ui()->RegisterMessageCallback(
      "getEmberConnections",
      base::BindRepeating(&EmberConnectionsHandler::HandleGet,
                          base::Unretained(this)));
  web_ui()->RegisterMessageCallback(
      "sendEmberConnection",
      base::BindRepeating(&EmberConnectionsHandler::HandleSend,
                          base::Unretained(this)));
  web_ui()->RegisterMessageCallback(
      "openEmberNetworkEditor",
      base::BindRepeating(&EmberConnectionsHandler::HandleOpenEditor,
                          base::Unretained(this)));
}

void EmberConnectionsHandler::OnJavascriptDisallowed() {
  weak_factory_.InvalidateWeakPtrs();
}

void EmberConnectionsHandler::HandleGet(const base::ListValue& args) {
  AllowJavascript();
  base::ThreadPool::PostTaskAndReplyWithResult(
      FROM_HERE, {base::MayBlock()},
      base::BindOnce(&ReadEmberFile, EmberDirectory(), "connections"),
      base::BindOnce(&EmberConnectionsHandler::OnState,
                     weak_factory_.GetWeakPtr(), args[0].Clone()));
}

void EmberConnectionsHandler::OnState(base::Value callback_id,
                                      std::optional<base::DictValue> state) {
  ResolveJavascriptCallback(
      callback_id, state ? base::Value(std::move(*state)) : base::Value());
}

void EmberConnectionsHandler::HandleSend(const base::ListValue& args) {
  if (const auto command = base::WriteJson(args[0])) {
    EmberSendTo("connect", *command);
  }
}

void EmberConnectionsHandler::HandleOpenEditor(const base::ListValue& args) {
  EmberSend("network");
}

}  // namespace ash::settings
