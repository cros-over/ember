#include <cstdlib>
#include <memory>
#include <string>
#include <utility>
#include <vector>

#include "ash/public/cpp/app_list/app_list_controller.h"
#include "ash/app_list/model/search/test_search_result.h"
#include "ash/app_list/test/app_list_test_helper.h"
#include "ash/public/cpp/ash_prefs.h"
#include "ash/test/ash_test_helper.h"
#include "ash/public/cpp/wallpaper/wallpaper_controller.h"
#include "base/command_line.h"
#include "base/files/file_util.h"
#include "base/i18n/case_conversion.h"
#include "base/run_loop.h"
#include "base/strings/string_number_conversions.h"
#include "base/strings/string_split.h"
#include "base/strings/utf_string_conversions.h"
#include "base/test/allow_check_is_test_for_testing.h"
#include "base/test/scoped_run_loop_timeout.h"
#include "base/test/task_environment.h"
#include "chromeos/ash/components/test/ash_test_suite.h"
#include "components/exo/input_method_surface_manager.h"
#include "components/exo/notification_surface_manager.h"
#include "components/exo/server/wayland_server_controller.h"
#include "components/exo/test/exo_test_data_exchange_delegate.h"
#include "components/exo/test/test_security_delegate.h"
#include "components/exo/toast_surface_manager.h"
#include "components/prefs/testing_pref_service.h"
#include "components/user_manager/user_names.h"
#include "ember/ember_launch.h"
#include "mojo/core/embedder/embedder.h"
#include "services/network/test/test_network_connection_tracker.h"
#include "third_party/skia/include/core/SkBitmap.h"
#include "third_party/skia/include/core/SkPixmap.h"
#include "ui/base/models/image_model.h"
#include "ui/compositor/test/test_context_factories.h"
#include "ui/gfx/codec/png_codec.h"

namespace {

struct App {
  std::string name;
  gfx::ImageSkia icon;
};

std::vector<App> ReadApps(const base::FilePath& directory) {
  std::string catalog;
  std::vector<App> apps;
  if (!directory.IsAbsolute() || !base::ReadFileToStringWithMaxSize(
          directory.AppendASCII("names"), &catalog, 512 * 513)) {
    return apps;
  }
  for (const auto& name : base::SplitString(catalog, "\n", base::KEEP_WHITESPACE,
                                            base::SPLIT_WANT_ALL)) {
    if (name.empty() || apps.size() >= 512) {
      break;
    }
    const auto path = directory.AppendASCII(base::NumberToString(apps.size()) + ".rgba");
    auto pixels = base::ReadFileToBytesWithMaxSize(path, 64 * 64 * 4);
    SkBitmap bitmap;
    bitmap.allocN32Pixels(64, 64);
    bitmap.eraseColor(0xff4771ba);
    if (pixels && pixels->size() == 64 * 64 * 4) {
      auto format = SkImageInfo::Make(64, 64, kRGBA_8888_SkColorType,
                                      kUnpremul_SkAlphaType);
      bitmap.writePixels(SkPixmap(format, pixels->data(), 64 * 4));
    }
    bitmap.setImmutable();
    apps.push_back({name, gfx::ImageSkia::CreateFrom1xBitmap(bitmap)});
  }
  return apps;
}

class Launcher : public ash::TestAppListClient {
 public:
  Launcher(ash::AppListTestHelper* helper, const base::FilePath& directory)
      : helper_(helper), socket_(directory.AppendASCII("launch")),
        apps_(ReadApps(directory)) {
    auto* model = helper_->model();
    for (size_t i = 0; i < apps_.size(); ++i) {
      auto* item = model->CreateAndAddItem(base::NumberToString(i));
      model->SetItemName(item, apps_[i].name);
      item->SetDefaultIconAndColor(apps_[i].icon, ash::IconColor(), false);
    }
    ash::AppListController::Get()->SetClient(this);
  }

  ~Launcher() override {
    ash::AppListController::Get()->SetClient(helper_->app_list_client());
  }

  void StartSearch(const std::u16string& query) override {
    std::vector<std::unique_ptr<ash::SearchResult>> results;
    const auto folded = base::i18n::FoldCase(query);
    for (size_t i = 0; !query.empty() && i < apps_.size(); ++i) {
      const auto title = base::UTF8ToUTF16(apps_[i].name);
      if (!base::i18n::FoldCase(title).contains(folded)) {
        continue;
      }
      auto result = std::make_unique<ash::TestSearchResult>();
      result->set_result_id(base::NumberToString(i));
      result->SetTitle(title);
      result->SetCategory(ash::AppListSearchResultCategory::kApps);
      result->set_result_type(ash::AppListSearchResultType::kInstalledApp);
      result->set_display_type(ash::SearchResultDisplayType::kList);
      result->set_display_score(1.0 / (results.size() + 1));
      result->SetIcon(ash::SearchResultIconInfo(
          ui::ImageModel::FromImageSkia(apps_[i].icon), 32));
      results.push_back(std::move(result));
    }
    helper_->search_model()->PublishResults(
        std::move(results), {ash::AppListSearchResultCategory::kApps});
  }

  void ActivateItem(int, const std::string& id, int,
                    ash::AppListLaunchedFrom, bool) override {
    Launch(id);
  }

  void OpenSearchResult(int, const std::string& id, int,
                        ash::AppListLaunchedFrom, ash::AppListLaunchType,
                        int, bool) override {
    Launch(id);
  }

 private:
  void Launch(const std::string& id) {
    if (ash::SendEmberLaunch(socket_.value(), id)) {
      ash::AppListController::Get()->DismissAppList();
    }
  }

  raw_ptr<ash::AppListTestHelper> helper_;
  const base::FilePath socket_;
  const std::vector<App> apps_;
};

class EmberShell : public ash::AshTestSuite {
 public:
  using AshTestSuite::AshTestSuite;

  int RunAllTests() override {
    unsetenv("FONTCONFIG_SYSROOT");
    base::CommandLine::ForCurrentProcess()->AppendSwitch("ember-native-input");
    base::test::TaskEnvironment tasks(
        base::test::TaskEnvironment::MainThreadType::UI);
    auto network_tracker = network::TestNetworkConnectionTracker::CreateInstance();
    TestingPrefServiceSimple prefs;
    ash::RegisterLocalStatePrefs(prefs.registry(), true);
    ui::TestContextFactories compositor(true, true);
    ash::AshTestHelper shell;
    ash::AshTestHelper::InitParams params;
    ash::LoginInfo guest;
    guest.account_id = user_manager::GuestAccountId();
    guest.user_type = user_manager::UserType::kGuest;
    params.users.push_back(std::move(guest));
    params.local_state = &prefs;
    params.context_factory = compositor.GetContextFactory();
    params.add_default_shelf_icon = false;
    shell.SetUp(std::move(params));
    {
      auto* flags = base::CommandLine::ForCurrentProcess();
      Launcher launcher(shell.app_list_test_helper(),
                        flags->GetSwitchValuePath("ember-apps"));
      auto image = base::ReadFileToBytesWithMaxSize(
          flags->GetSwitchValuePath("ember-wallpaper"), 16 * 1024 * 1024);
      if (image) {
        SkBitmap bitmap = gfx::PNGCodec::Decode(*image);
        if (!bitmap.drawsNothing()) {
          ash::WallpaperController::Get()->ShowOneShotWallpaper(
              gfx::ImageSkia::CreateFrom1xBitmap(bitmap));
        }
      }
      auto security = std::make_unique<exo::test::TestSecurityDelegate>();
      security->SetCanAccessRemoteShell(false);
      security->SetCanSetRestoreInfo(false);
      security->SetCanSetSystemModal(false);
      security->SetCanAccessDesks(false);
      exo::WaylandServerController server(
          std::make_unique<exo::TestDataExchangeDelegate>(), std::move(security),
          nullptr, nullptr, nullptr);
      base::test::ScopedDisableRunLoopTimeout desktop_session;
      base::RunLoop().Run();
    }
    shell.TearDown();
    return 0;
  }
};

}  // namespace

int main(int argc, char** argv) {
  base::test::AllowCheckIsTestForTesting();
  EmberShell shell(argc, argv);
  mojo::core::Init();
  return shell.Run();
}
