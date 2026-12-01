// TBL-012 的 **WinForms 控件 → AT-SPI 角色** 唯一映射表。
//
// 为什么单独一个文件：同一张表原来在两条通路上各写了一遍，已经分叉（实测 2026-12-01）：
//   · `Bridge.cs`（MOD-63，写 AT-SPI over D-Bus）：AccessibleRole.Text→`text`、
//     LinkLabel→`label`、未知 ToolStripItem→`filler`、TabPage→`panel`、ListView→`table`、
//     不带 action、按「控件类型优先」；
//   · `TreeDumper.cs` 的 WinForms 分支（ACC-027 的 IF-071 JSON）：Text→`entry`、
//     LinkLabel→`link`、未知 ToolStripItem→`unknown`、TabPage→`page tab`、ListView→`list`、
//     按「AccessibleRole 优先」。
// 两条通路读的是同一棵活的控件树，角色必须逐条相等；所以两张表合成这一份，
//   由 `winforms-a11y.csproj`（默认编译本目录所有 .cs）与 `LdpA11y.csproj`
//   （`<Compile Include=... Link=...>`）共用。
//
// 口径（TBL-012 / IF-051）：
//   1. 显式设置过的 `AccessibleRole`（≠ Default/None）优先——可访问属性是权威语义；
//   2. 否则按 ToolStrip/ToolStripItem 子类映射，再按控件类型名映射；
//   3. 未知一律 `filler`（TBL-012 明确：快照里出现 `unknown` 即红），**不伪造**具体角色；
//   4. role 名只用 AT-SPI 角色名（`push button`/`entry`/`combo box`/…，见 TBL-012）；
//   5. `action` 只在「有可点击语义」的角色上置 1（push button/check box/radio button/menu item），
//      由调用方决定是否使用（Bridge 用它填 `has_action`）。
//
// 本文件**只反射**、不引用 System.Windows.Forms：LdpA11y 不能为 WinForms 样本拖入框架依赖，
//   winforms-a11y 钩子也必须在任意进程里可安全加载。
using System;
using System.Reflection;

namespace Ldp.WinFormsA11y
{
    internal static class WinFormsRoleMap
    {
        /// <summary>返回 AT-SPI 角色名；`action` 报告是否具备「点击」动作。</summary>
        internal static string RoleFor(object o, bool isRoot, Type toolStripType, Type toolStripItemType,
                                       ref int action)
        {
            action = 0;
            if (o == null) return "filler";
            Type t = o.GetType();
            if (isRoot) return "frame";

            // ① 显式 AccessibleRole（权威语义）。`Default` = 没设过 ⇒ 继续按类型映射；
            //    `None` = 显式声明无角色 ⇒ filler；识别不了的自定义枚举值也下沉到类型映射
            //    （不把可访问属性当噪声覆盖类型语义）。
            switch (AccessibleRoleName(o))
            {
                case "PushButton":
                case "ButtonDropDown":
                case "ButtonMenu":
                case "SplitButton":
                    action = 1;
                    return "push button";
                case "CheckButton":
                    action = 1;
                    return "check box";
                case "RadioButton":
                    action = 1;
                    return "radio button";
                case "ComboBox":
                case "DropList":
                    return "combo box";
                case "List":
                    return "list";
                case "ListItem":
                    return "list item";
                case "StaticText":
                    return "label";
                case "Text":
                    // MSAA 的 ROLE_SYSTEM_TEXT：AT-SPI 侧的可编辑文本语义 = entry（TBL-012 TextBox→entry）。
                    return "entry";
                case "MenuBar":
                    return "menu bar";
                case "MenuItem":
                    action = 1;
                    return "menu item";
                case "Pane":
                case "Client":
                case "Grouping":
                    return "panel";
                case "Window":
                case "TitleBar":
                    return "frame";
                case "Dialog":
                    return "dialog";
                case "ToolBar":
                    return "tool bar";
                case "StatusBar":
                    return "status bar";
                case "PageTab":
                    return "page tab";
                case "PageTabList":
                    return "page tab list";
                case "Table":
                    return "table";
                case "Cell":
                    return "table cell";
                case "Link":
                    return "link";
                case "Graphic":
                    return "image";
                case "Separator":
                    return "separator";
                case "ProgressBar":
                    return "progress bar";
                case "Slider":
                    return "slider";
                case "SpinButton":
                    return "spin button";
                case "ScrollBar":
                    return "scroll bar";
                case "WhiteSpace":
                    return "filler";
                case "None":
                    return "filler";
            }

            // ② ToolStrip 宿主（MenuStrip/StatusStrip 是 ToolStrip 子类）
            if (toolStripType != null && toolStripType.IsAssignableFrom(t))
            {
                if (t.Name == "MenuStrip") return "menu bar";
                if (t.Name == "StatusStrip") return "status bar";
                return "tool bar";
            }

            // ③ ToolStripItem（不是 Control，但同样是可访问对象）
            if (toolStripItemType != null && toolStripItemType.IsAssignableFrom(t))
            {
                switch (t.Name)
                {
                    case "ToolStripMenuItem":
                    case "ToolStripDropDownItem":
                    case "ToolStripDropDownButton":
                    case "ToolStripSplitButton":
                        action = 1;
                        return "menu item";
                    case "ToolStripButton":
                        action = 1;
                        return "push button";
                    case "ToolStripComboBox":
                        return "combo box";
                    case "ToolStripTextBox":
                        return "entry";
                    case "ToolStripLabel":
                    case "ToolStripStatusLabel":
                        return "label";
                    case "ToolStripProgressBar":
                        return "progress bar";
                    case "ToolStripSeparator":
                        return "separator";
                    default:
                        return "filler";   // 不做 "unknown"（TBL-012：unknown 即红）
                }
            }

            // ④ Control 类型兜底
            switch (t.Name)
            {
                case "Form":
                    return "frame";
                case "Button":
                case "ButtonBase":
                    action = 1;
                    return "push button";
                case "CheckBox":
                    action = 1;
                    return "check box";
                case "RadioButton":
                    action = 1;
                    return "radio button";
                case "TextBox":
                case "RichTextBox":
                case "MaskedTextBox":
                    return "entry";
                case "ListBox":
                case "CheckedListBox":
                case "ListView":
                    return "list";
                case "ComboBox":
                    return "combo box";
                case "Label":
                    return "label";
                case "LinkLabel":
                    return "link";     // TBL-012 Hyperlink→link；不再与 Label 混同
                case "Panel":
                case "GroupBox":
                case "SplitContainer":
                    return "panel";
                case "TabControl":
                    return "page tab list";
                case "TabPage":
                    return "page tab"; // TBL-012 Tab→page tab list/page tab
                case "MenuStrip":
                    return "menu bar";
                case "StatusStrip":
                    return "status bar";
                case "ToolStrip":
                    return "tool bar";
                case "TrackBar":
                    return "slider";
                case "ProgressBar":
                    return "progress bar";
                case "NumericUpDown":
                    return "spin button";
                case "TreeView":
                    return "tree";
                case "DataGridView":
                    return "table";
                case "PictureBox":
                    return "image";
                default:
                    return "filler";
            }
        }

        // 反射读 `AccessibleRole` 枚举名：属性不存在/异常/非枚举一律当「未设置」。
        private static string AccessibleRoleName(object o)
        {
            try
            {
                PropertyInfo pi = o.GetType().GetProperty("AccessibleRole", BindingFlags.Public | BindingFlags.Instance);
                if (pi == null || !pi.PropertyType.IsEnum) return null;
                object v = pi.GetValue(o, null);
                return v == null ? null : v.ToString();
            }
            catch
            {
                return null;
            }
        }
    }
}
