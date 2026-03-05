#!/bin/bash
# Prepare Find My app: open it, click Items tab, wait for UI to settle.
# Used by the poller before taking a screenshot.

set -e

# Open Find My if not running
open -a FindMy 2>/dev/null || true
sleep 2

# Click Items tab via AppleScript
osascript -e '
tell application "System Events"
    tell process "FindMy"
        set frontmost to true
        delay 1
        -- Try to find and click Items radio button
        try
            set tabGroups to every tab group of every group of every group of every group of every group of every group of every group of every group of every group of every group of every group of every group of every group of window 1
            repeat with tg in tabGroups
                repeat with innerTg in tg
                    try
                        set rbs to every radio button of innerTg
                        repeat with rb in rbs
                            if title of rb is "Items" then
                                click rb
                                return
                            end if
                        end repeat
                    end try
                end repeat
            end repeat
        end try
    end tell
end tell
' 2>/dev/null || echo "Warning: Could not click Items tab (may already be selected)"

sleep 1
echo "Find My prepared"
