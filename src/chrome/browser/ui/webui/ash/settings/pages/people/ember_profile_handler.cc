#include "chrome/browser/ui/webui/ash/settings/pages/people/ember_profile_handler.h"

#include <string>
#include <utility>
#include <vector>

#include "ash/system/unified/ember_controls.h"
#include "base/files/file_util.h"
#include "base/functional/bind.h"
#include "base/memory/ref_counted_memory.h"
#include "base/strings/strcat.h"
#include "base/strings/string_number_conversions.h"
#include "base/strings/string_util.h"
#include "base/task/thread_pool.h"
#include "content/public/browser/web_ui.h"
#include "content/public/browser/web_ui_data_source.h"

namespace ash::settings {

namespace {

constexpr char kPicturePrefix[] = "ember-avatars/";

scoped_refptr<base::RefCountedMemory> LoadPicture(
    const base::FilePath& directory,
    const std::string& path) {
  int index;
  const auto state = ReadEmberStatus(directory);
  const std::string* picture = state ? state->FindString("picture") : nullptr;
  const auto name =
      base::RemovePrefix(path, kPicturePrefix)
          .and_then([](auto rest) { return base::RemoveSuffix(rest, ".png"); });
  if (picture && name && base::StringToInt(*name, &index)) {
    auto data = base::ReadFileToBytesWithMaxSize(
        base::FilePath(*picture).DirName().AppendASCII(
            base::StrCat({base::NumberToString(index), ".png"})),
        1024 * 1024);
    if (data) {
      return base::MakeRefCounted<base::RefCountedBytes>(std::move(*data));
    }
  }
  return base::MakeRefCounted<base::RefCountedBytes>();
}

}  // namespace

EmberProfileHandler::EmberProfileHandler() = default;
EmberProfileHandler::~EmberProfileHandler() = default;

void EmberProfileHandler::AddPictures(content::WebUIDataSource* source) {
  source->SetRequestFilter(
      base::BindRepeating([](const std::string& path) {
        return path.starts_with(kPicturePrefix);
      }),
      base::BindRepeating([](const std::string& path,
                             content::WebUIDataSource::GotDataCallback done) {
        base::ThreadPool::PostTaskAndReplyWithResult(
            FROM_HERE, {base::MayBlock()},
            base::BindOnce(&LoadPicture, EmberDirectory(), path),
            std::move(done));
      }));
}

void EmberProfileHandler::RegisterMessages() {
  web_ui()->RegisterMessageCallback(
      "getEmberProfile", base::BindRepeating(&EmberProfileHandler::HandleGet,
                                             base::Unretained(this)));
  web_ui()->RegisterMessageCallback(
      "setEmberProfile", base::BindRepeating(&EmberProfileHandler::HandleSet,
                                             base::Unretained(this)));
}

void EmberProfileHandler::OnJavascriptDisallowed() {
  weak_factory_.InvalidateWeakPtrs();
}

void EmberProfileHandler::HandleGet(const base::ListValue& args) {
  AllowJavascript();
  EmberSend("refresh");
  base::ThreadPool::PostTaskAndReplyWithResult(
      FROM_HERE, {base::MayBlock()},
      base::BindOnce(&ReadEmberStatus, EmberDirectory()),
      base::BindOnce(&EmberProfileHandler::OnProfile,
                     weak_factory_.GetWeakPtr(), args[0].Clone()));
}

void EmberProfileHandler::OnProfile(base::Value callback_id,
                                    std::optional<base::DictValue> state) {
  ResolveJavascriptCallback(
      callback_id, state ? base::Value(std::move(*state)) : base::Value());
}

void EmberProfileHandler::HandleSet(const base::ListValue& args) {
  EmberSend(base::StrCat({"profile:", args[0].GetString(), ":",
                          base::NumberToString(args[2].GetInt()), ":",
                          args[3].GetBool() ? "1" : "0", ":",
                          args[1].GetString()}));
}

}  // namespace ash::settings
