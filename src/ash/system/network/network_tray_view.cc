// Copyright 2018 The Chromium Authors
// Use of this source code is governed by a BSD-style license that can be
// found in the LICENSE file.

#include "ash/system/network/network_tray_view.h"

#include <utility>

#include "ash/login/ember_greeter.h"
#include "ash/public/cpp/network_icon_image_source.h"
#include "ash/resources/vector_icons/vector_icons.h"
#include "ash/session/session_controller_impl.h"
#include "ash/shell.h"
#include "ash/strings/grit/ash_strings.h"
#include "ash/system/model/system_tray_model.h"
#include "ash/system/network/active_network_icon.h"
#include "ash/system/network/network_icon.h"
#include "ash/system/network/network_icon_animation.h"
#include "ash/system/network/tray_network_state_model.h"
#include "ash/system/tray/tray_constants.h"
#include "ash/system/unified/ember_controls.h"
#include "base/strings/strcat.h"
#include "base/strings/utf_string_conversions.h"
#include "base/task/thread_pool.h"
#include "ui/accessibility/ax_enums.mojom.h"
#include "ui/accessibility/ax_node_data.h"
#include "ui/base/metadata/metadata_impl_macros.h"
#include "ui/gfx/image/canvas_image_source.h"
#include "ui/gfx/paint_vector_icon.h"
#include "ui/views/accessibility/view_accessibility.h"
#include "ui/views/controls/image_view.h"

namespace ash {

NetworkTrayView::NetworkTrayView(Shelf* shelf) : TrayItemView(shelf) {
  Shell::Get()->system_tray_model()->network_state_model()->AddObserver(this);
  Shell::Get()->session_controller()->AddObserver(this);
  CreateImageView();

  GetViewAccessibility().SetRole(ax::mojom::Role::kImage);

  UpdateConnectionStatus(true /* notify_a11y */);

  if (!EmberDirectory().empty()) {
    linux_timer_.Start(FROM_HERE, base::Seconds(3), this,
                       &NetworkTrayView::PollLinuxNetwork);
    PollLinuxNetwork();
  }
}

NetworkTrayView::~NetworkTrayView() {
  network_icon::NetworkIconAnimation::GetInstance()->RemoveObserver(this);
  Shell::Get()->system_tray_model()->network_state_model()->RemoveObserver(
      this);
  Shell::Get()->session_controller()->RemoveObserver(this);
}

std::u16string NetworkTrayView::GetAccessibleNameString() const {
  return GetTooltipText();
}

views::View* NetworkTrayView::GetTooltipHandlerForPoint(
    const gfx::Point& point) {
  return GetLocalBounds().Contains(point) ? this : nullptr;
}

void NetworkTrayView::HandleLocaleChange() {
  UpdateConnectionStatus(false /* notify_a11y */);
}

void NetworkTrayView::OnThemeChanged() {
  TrayItemView::OnThemeChanged();
  UpdateNetworkStateHandlerIcon();
}

void NetworkTrayView::UpdateLabelOrImageViewColor(bool active) {
  TrayItemView::UpdateLabelOrImageViewColor(active);

  UpdateNetworkStateHandlerIcon();
}

void NetworkTrayView::NetworkIconChanged() {
  UpdateNetworkStateHandlerIcon();
  UpdateConnectionStatus(false /* notify_a11y */);
}

void NetworkTrayView::OnSessionStateChanged(
    session_manager::SessionState state) {
  UpdateNetworkStateHandlerIcon();
}

void NetworkTrayView::ActiveNetworkStateChanged() {
  UpdateNetworkStateHandlerIcon();
  UpdateConnectionStatus(true /* notify _a11y */);
}

void NetworkTrayView::NetworkListChanged() {
  UpdateNetworkStateHandlerIcon();
}

void NetworkTrayView::UpdateIcon(bool tray_icon_visible,
                                 const gfx::ImageSkia& image) {
  image_view()->SetImage(ui::ImageModel::FromImageSkia(image));
  SetVisible(tray_icon_visible);
  SchedulePaint();
}

void NetworkTrayView::PollLinuxNetwork() {
  base::ThreadPool::PostTaskAndReplyWithResult(
      FROM_HERE, {base::MayBlock()},
      base::BindOnce(&ReadEmberStatus, EmberDirectory()),
      base::BindOnce(&NetworkTrayView::OnLinuxNetwork,
                     weak_ptr_factory_.GetWeakPtr()));
}

void NetworkTrayView::OnLinuxNetwork(std::optional<base::DictValue> state) {
  if (!state || state == linux_state_) {
    return;
  }
  linux_state_ = std::move(state);
  UpdateNetworkStateHandlerIcon();
  UpdateConnectionStatus(true /* notify_a11y */);
}

gfx::ImageSkia NetworkTrayView::GetLinuxImage() {
  if (!linux_state_ || !GetColorProvider()) {
    return gfx::ImageSkia();
  }
  const SkColor color = network_icon::GetDefaultColorForIconType(
      GetColorProvider(), GetIconType());
  if (!linux_state_->FindBool("connected").value_or(false)) {
    const std::string* connection = linux_state_->FindString("connection");
    return gfx::CreateVectorIcon(connection && *connection == "Off"
                                     ? kUnifiedMenuWifiOffIcon
                                     : kUnifiedMenuWifiNoConnectionIcon,
                                 kUnifiedTrayIconSize, color);
  }
  if (linux_state_->FindBool("wired").value_or(false)) {
    return gfx::CreateVectorIcon(kNetworkEthernetIcon, kUnifiedTrayIconSize,
                                 color);
  }
  const int signal = linux_state_->FindInt("signal").value_or(100);
  return gfx::CanvasImageSource::MakeImageSkia<
      network_icon::SignalStrengthImageSource>(
      network_icon::ARCS, color,
      gfx::Size(kUnifiedTrayIconSize, kUnifiedTrayIconSize),
      std::clamp((signal + 24) / 25, 1, network_icon::kNumNetworkImages - 1),
      kUnifiedTrayNetworkIconPadding);
}

void NetworkTrayView::UpdateNetworkStateHandlerIcon() {
  if (EmberGreeter::Get()) {
    SetVisible(false);
    return;
  }
  if (!EmberDirectory().empty()) {
    const gfx::ImageSkia image = GetLinuxImage();
    UpdateIcon(!image.isNull(), image);
    return;
  }
  bool animating = false;
  gfx::ImageSkia image =
      Shell::Get()->system_tray_model()->active_network_icon()->GetImage(
          GetColorProvider(), GetIconType(), &animating);
  bool show_in_tray = !image.isNull();
  UpdateIcon(show_in_tray, image);
  if (animating) {
    network_icon::NetworkIconAnimation::GetInstance()->AddObserver(this);
  } else {
    network_icon::NetworkIconAnimation::GetInstance()->RemoveObserver(this);
  }
}

void NetworkTrayView::UpdateConnectionStatus(bool notify_a11y) {
  std::u16string prev_accessible_name = GetViewAccessibility().GetCachedName();
  std::u16string accessible_name;
  std::u16string tooltip;
  if (EmberDirectory().empty()) {
    Shell::Get()
        ->system_tray_model()
        ->active_network_icon()
        ->GetConnectionStatusStrings(&accessible_name, &accessible_description_,
                                     &tooltip);
  } else if (linux_state_) {
    const std::string* network = linux_state_->FindString("network");
    const std::string* connection = linux_state_->FindString("connection");
    tooltip = base::UTF8ToUTF16(
        base::StrCat({network ? *network : "Network", ": ",
                      connection ? *connection : "Unavailable"}));
    accessible_name = tooltip;
  }
  GetViewAccessibility().SetName(accessible_name);
  if (notify_a11y && !accessible_name.empty() &&
      accessible_name != prev_accessible_name) {
    NotifyAccessibilityEventDeprecated(ax::mojom::Event::kAlert, true);
  }

  if (!accessible_description_.empty()) {
    GetViewAccessibility().SetDescription(accessible_description_);
  } else {
    GetViewAccessibility().RemoveDescription();
  }

  SetTooltipText(tooltip);
}

network_icon::IconType NetworkTrayView::GetIconType() {
  // OOBE has a white background that makes regular tray icons not visible.
  if (Shell::Get()->session_controller()->GetSessionState() ==
      session_manager::SessionState::OOBE) {
    return network_icon::ICON_TYPE_TRAY_OOBE;
  }
  // Active tray has a different icon color.
  if (is_active()) {
    return network_icon::ICON_TYPE_TRAY_ACTIVE;
  }
  return network_icon::ICON_TYPE_TRAY_REGULAR;
}

BEGIN_METADATA(NetworkTrayView)
END_METADATA

}  // namespace ash
