#include "chrome/browser/ui/webui/ash/settings/pages/device/ember_devices_handler.h"

#include <algorithm>
#include <string>
#include <utility>

#include "ash/constants/ash_pref_names.h"
#include "ash/ime/ime_controller_impl.h"
#include "ash/session/session_controller_impl.h"
#include "ash/shell.h"
#include "ash/system/unified/ember_controls.h"
#include "base/functional/bind.h"
#include "base/json/json_writer.h"
#include "base/task/thread_pool.h"
#include "components/prefs/pref_service.h"
#include "content/public/browser/web_ui.h"
#include "ui/display/manager/display_manager.h"
#include "ui/display/manager/util/display_manager_util.h"
#include "ui/display/screen.h"

namespace ash::settings {

namespace {

PrefService* GetPrefs() {
  return Shell::Get()->session_controller()->GetActivePrefService();
}

// Tells Ash and its Linux applications about keyboard changes in the X server.
void UpdateKeyboard(const base::DictValue& state) {
  const auto* keyboard = state.FindDict("keyboard");
  if (!keyboard) {
    return;
  }
  const auto* layout = keyboard->FindString("xkb");
  auto* ime = Shell::Get()->ime_controller();
  if (layout && !layout->empty() && *layout != ime->keyboard_layout_name()) {
    ime->SetKeyboardLayoutName(*layout);
  }
  if (const auto* repeat = keyboard->FindDict("repeat")) {
    auto* prefs = GetPrefs();
    prefs->SetBoolean(prefs::kXkbAutoRepeatEnabled,
                      repeat->FindBool("on").value_or(true));
    prefs->SetInteger(prefs::kXkbAutoRepeatDelay,
                      repeat->FindInt("delay").value_or(500));
    prefs->SetInteger(
        prefs::kXkbAutoRepeatInterval,
        1000 / std::max(repeat->FindInt("rate").value_or(30), 1));
  }
}

}  // namespace

EmberDevicesHandler::EmberDevicesHandler() = default;
EmberDevicesHandler::~EmberDevicesHandler() = default;

void EmberDevicesHandler::RegisterMessages() {
  web_ui()->RegisterMessageCallback(
      "getEmberDevices", base::BindRepeating(&EmberDevicesHandler::HandleGet,
                                             base::Unretained(this)));
  web_ui()->RegisterMessageCallback(
      "sendEmberDevice", base::BindRepeating(&EmberDevicesHandler::HandleSend,
                                             base::Unretained(this)));
  web_ui()->RegisterMessageCallback(
      "setEmberZoom", base::BindRepeating(&EmberDevicesHandler::HandleSetZoom,
                                          base::Unretained(this)));
  web_ui()->RegisterMessageCallback(
      "setEmberNightLight",
      base::BindRepeating(&EmberDevicesHandler::HandleSetNightLight,
                          base::Unretained(this)));
}

void EmberDevicesHandler::OnJavascriptDisallowed() {
  weak_factory_.InvalidateWeakPtrs();
}

void EmberDevicesHandler::HandleGet(const base::ListValue& args) {
  AllowJavascript();
  base::ThreadPool::PostTaskAndReplyWithResult(
      FROM_HERE, {base::MayBlock()},
      base::BindOnce(&ReadEmberFile, EmberDirectory(), "devices"),
      base::BindOnce(&EmberDevicesHandler::OnState, weak_factory_.GetWeakPtr(),
                     args[0].Clone()));
}

void EmberDevicesHandler::OnState(base::Value callback_id,
                                  std::optional<base::DictValue> state) {
  if (!state) {
    ResolveJavascriptCallback(callback_id, base::Value());
    return;
  }
  UpdateKeyboard(*state);
  const auto& info = Shell::Get()->display_manager()->GetDisplayInfo(
      display::Screen::Get()->GetPrimaryDisplay().id());
  base::ListValue zooms;
  for (float zoom : display::GetDisplayZoomFactors(display::ManagedDisplayMode(
           info.bounds_in_native().size(), 60, false, true,
           info.device_scale_factor()))) {
    zooms.Append(zoom);
  }
  state->Set("zoom", info.zoom_factor());
  state->Set("zooms", std::move(zooms));
  state->Set("night", GetPrefs()->GetBoolean(prefs::kNightLightEnabled));
  state->Set("warmth", GetPrefs()->GetDouble(prefs::kNightLightTemperature));
  ResolveJavascriptCallback(callback_id, base::Value(std::move(*state)));
}

void EmberDevicesHandler::HandleSend(const base::ListValue& args) {
  if (const auto command = base::WriteJson(args[0])) {
    EmberSendTo("device", *command);
  }
}

void EmberDevicesHandler::HandleSetZoom(const base::ListValue& args) {
  const double zoom = std::clamp(args[0].GetDouble(), 0.25, 5.0);
  Shell::Get()->display_manager()->UpdateZoomFactor(
      display::Screen::Get()->GetPrimaryDisplay().id(), zoom);
  if (const auto command = base::WriteJson(
          base::DictValue().Set("action", "zoom").Set("value", zoom))) {
    EmberSendTo("device", *command);
  }
}

void EmberDevicesHandler::HandleSetNightLight(const base::ListValue& args) {
  GetPrefs()->SetDouble(prefs::kNightLightTemperature,
                        std::clamp(args[1].GetDouble(), 0.0, 1.0));
  GetPrefs()->SetBoolean(prefs::kNightLightEnabled, args[0].GetBool());
}

}  // namespace ash::settings
