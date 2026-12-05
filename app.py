"""Sistema de gestión de operaciones (MVP): trazabilidad de lotes para exportación.

Ejecutar con:  streamlit run app.py
Los datos se guardan en SQLite local (operations.db), que se crea automáticamente.

Rediseño visual: sidebar compacto de 5 secciones (Dashboard, Notification, Ticket,
Customer, Knowledge Base), paleta con acento verde, tarjetas KPI limpias, badges
tipo píldora, tablas más ligeras. La lógica de negocio y el esquema no cambian.
"""
from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import html
import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager, nullcontext
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

st.set_page_config(page_title="TrazaData", page_icon="🌿", layout="wide")

DB_PATH = Path(os.environ.get("OPS_DB_PATH", Path(__file__).parent / "operations.db"))

# Pon True para exigir inicio de sesión. El código de autenticación queda intacto.
AUTH_ENABLED = True

# ---------------------------------------------------------------------------
# Constantes. Los valores guardados en la base de datos siguen en inglés (esquema
# intacto); la interfaz los muestra en español con el diccionario ES.
# ---------------------------------------------------------------------------
PAGES = ["Resolution Hub", "Shipments", "Batches & Products", "Exceptions", "Tasks", "Analytics", "Settings", "Customer"]
PAGE_LABELS = {"Resolution Hub": "Centro de resolución", "Shipments": "Envíos", "Batches & Products": "Lotes y productos",
               "Exceptions": "Excepciones", "Tasks": "Tareas", "Analytics": "Analítica", "Settings": "Configuración"}

# Navegación compacta de 5 elementos (mapea a páginas existentes; ver NAV_MAP).
NAV_ITEMS = ["Dashboard", "Notification", "Ticket", "Customer", "Knowledge Base"]
NAV_ICONS = {"Dashboard": "▦", "Notification": "◔", "Ticket": "✦", "Customer": "◈", "Knowledge Base": "▤"}
NAV_MAP = {
    "Dashboard": "Resolution Hub",
    "Notification": "Notification Feed", # Changed from "Tasks"
    "Ticket": "Tasks", 
    "Customer": "Customer",
    "Knowledge Base": "Analytics",
}

NAV_SUB = {
    "Dashboard": [("Resolution Hub", "Centro de resolución")],
    "Notification": [("Notification Feed", "Feed de Notificaciones")], # Changed from Tasks
    "Ticket": [("Tasks", "Lista de Tickets"), ("Ticket Workspace", "Workspace (Detalle)")], 
    "Customer": [("Shipments", "Envíos"), ("Batches & Products", "Lotes y productos")],
    "Knowledge Base": [("Analytics", "Analítica"), ("Settings", "Configuración")],
}

MILESTONES = ["Order Created", "Picked Up", "In Transit", "Delivered"]
USER_EVENT_TYPES = ["Picked Up", "In Transit", "Delivered", "Checkpoint"]
EXC_TYPES = ["Quantity mismatch", "Documentation missing", "Customs hold", "Carrier delay",
             "Quality issue", "Damaged goods", "Temperature deviation", "Other"]
EXC_STATUSES = ["Open", "In Progress", "Resolved"]
TASK_TYPES = ["Count verification", "Documentation", "Customs follow-up", "Carrier follow-up",
              "Quality check", "Customer communication", "Other"]
TASK_STATUSES = ["To Do", "In Progress", "Done"]
TASK_MODES = ["Active", "Passive"]
TASK_PRIORITIES = ["Low", "Medium", "High"]
PRIORITY_ES = {"Low": "Baja", "Medium": "Media", "High": "Alta"}
UNASSIGNED = "Unassigned"

# Contactos y canales. WhatsApp sigue simulado: la tabla solo guarda el consentimiento.
CONTACT_ROLES = ["client", "team"]
CONTACT_ROLE_ES = {"client": "Cliente", "team": "Equipo"}
CHANNELS = ["whatsapp", "trazadata", "ambos"]
CHANNEL_ES = {"whatsapp": "WhatsApp", "trazadata": "TrazaData", "ambos": "Ambos"}

ES = {
    "Open": "Abierta", "In Progress": "En curso", "Resolved": "Resuelta", "To Do": "Por hacer", "Done": "Hecha",
    "Active": "Activa", "Passive": "Pasiva", UNASSIGNED: "Sin asignar", "All": "Todos",
    "Order Created": "Pedido creado", "Picked Up": "Recogido", "In Transit": "En tránsito", "Delivered": "Entregado",
    "Checkpoint": "Punto de control", "Exception Raised": "Excepción registrada",
    "Exception Resolved": "Excepción resuelta",
    "Quantity mismatch": "Diferencia de cantidad", "Documentation missing": "Documentación faltante",
    "Customs hold": "Retención aduanera", "Carrier delay": "Retraso del transportista",
    "Quality issue": "Problema de calidad", "Damaged goods": "Mercancía dañada",
    "Temperature deviation": "Desviación de temperatura", "Other": "Otro",
    "Count verification": "Verificación de conteo", "Documentation": "Documentación",
    "Customs follow-up": "Seguimiento aduanero", "Carrier follow-up": "Seguimiento al transportista",
    "Quality check": "Control de calidad", "Customer communication": "Comunicación con el cliente",
}
STAGE_ES = {"Order Created": "Pedido creado", "Picked Up": "Recogido", "In Transit": "En tránsito",
            "Exception": "Excepción", "Resolved": "Resuelta"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]
MESES_ABR = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
DIAS_LARGO = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

# Paleta con acento verde. Tonos de relleno con texto blanco verificados (>=4.5:1).
RED, YELLOW, BLUE, GREEN, GRAY, PURPLE = "#B42318", "#B54708", "#1D5FD1", "#067647", "#475467", "#6941C6"
ACCENT, ACCENT_DARK = "#12B76A", "#039855"

# Badges tipo píldora: fondo pastel + texto oscuro con contraste.
PILL = {
    "Open":        ("#FEE4E2", "#912018"),
    "In Progress": ("#DCE7FE", "#1D3A8A"),
    "Resolved":    ("#D1FADF", "#05603A"),
    "To Do":       ("#EAECF0", "#344054"),
    "Done":        ("#D1FADF", "#05603A"),
    "Active":      ("#DCE7FE", "#1D3A8A"),
    "Passive":     ("#EDE4FF", "#4A1FB8"),
    UNASSIGNED:    ("#EAECF0", "#344054"),
    "Order Created": ("#EAECF0", "#344054"),
    "Picked Up":     ("#DCE7FE", "#1D3A8A"),
    "In Transit":    ("#DCE7FE", "#1D3A8A"),
    "Delivered":     ("#D1FADF", "#05603A"),
    "EJEMPLO":       ("#EAECF0", "#475467"),
}
EXC_COLORS = {"Open": RED, "In Progress": BLUE, "Resolved": GREEN}   # usado por altair/tablas
TASK_COLORS = {"To Do": GRAY, "In Progress": BLUE, "Done": GREEN}
SHIP_COLORS = {"Order Created": GRAY, "Picked Up": BLUE, "In Transit": BLUE, "Delivered": GREEN}

B_ON, B_LATE = "Real a tiempo", "Real con retraso"
B_POT, B_PEND = "Retraso potencial (vs hoy)", "Pendiente (según plan)"

DEFAULT_SETTINGS = {
    "current_user": "Ana Rivera",
    "team_members": "Ana Rivera, Luis Pérez, Marta Gómez, Customs Team, Logistics Team, Quality Team",
    "at_risk_days": "2",
    "daily_capacity": "4",
    "sample_seeded": "0",
    "cust_favorites": "[]",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sku TEXT NOT NULL UNIQUE, name TEXT NOT NULL, category TEXT DEFAULT '',
  unit TEXT NOT NULL DEFAULT 'kg', is_sample INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS batches(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_code TEXT NOT NULL UNIQUE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  quantity REAL NOT NULL CHECK(quantity > 0),
  production_date TEXT NOT NULL, notes TEXT DEFAULT '',
  is_sample INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS shipments(
  id TEXT PRIMARY KEY, customer TEXT NOT NULL, destination TEXT NOT NULL, carrier TEXT DEFAULT '',
  order_date TEXT NOT NULL, planned_pickup TEXT NOT NULL, planned_transit TEXT NOT NULL,
  planned_delivery TEXT NOT NULL, is_sample INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS shipment_batches(
  shipment_id TEXT NOT NULL REFERENCES shipments(id) ON DELETE CASCADE,
  batch_id INTEGER NOT NULL UNIQUE REFERENCES batches(id) ON DELETE CASCADE,
  PRIMARY KEY (shipment_id, batch_id));
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  shipment_id TEXT NOT NULL REFERENCES shipments(id) ON DELETE CASCADE,
  event_type TEXT NOT NULL, event_date TEXT NOT NULL, notes TEXT DEFAULT '',
  created_by TEXT DEFAULT '', is_sample INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS exceptions(
  id TEXT PRIMARY KEY,
  shipment_id TEXT REFERENCES shipments(id) ON DELETE CASCADE,
  batch_id INTEGER REFERENCES batches(id) ON DELETE CASCADE,
  exc_type TEXT NOT NULL, description TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Open',
  assignee TEXT DEFAULT 'Unassigned', created_date TEXT NOT NULL, due_date TEXT NOT NULL,
  resolved_at TEXT, resolution_notes TEXT DEFAULT '', is_sample INTEGER NOT NULL DEFAULT 0,
  CHECK(shipment_id IS NOT NULL OR batch_id IS NOT NULL));
CREATE TABLE IF NOT EXISTS tasks(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT DEFAULT '',
  task_type TEXT NOT NULL, mode TEXT NOT NULL DEFAULT 'Active', blocked_by TEXT DEFAULT '',
  assignee TEXT DEFAULT 'Unassigned', status TEXT NOT NULL DEFAULT 'To Do',
  priority TEXT NOT NULL DEFAULT 'Medium',
  exception_id TEXT REFERENCES exceptions(id) ON DELETE CASCADE,
  shipment_id TEXT REFERENCES shipments(id) ON DELETE CASCADE,
  scheduled_date TEXT NOT NULL, due_at TEXT NOT NULL, created_at TEXT NOT NULL,
  completed_at TEXT, parent_id TEXT DEFAULT '', is_sample INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS notes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT NOT NULL, entity_id TEXT NOT NULL DEFAULT '',
  author TEXT DEFAULT '', body TEXT NOT NULL, created_at TEXT NOT NULL,
  is_sample INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id TEXT NOT NULL,
  channel TEXT NOT NULL DEFAULT 'internal',
  direction TEXT NOT NULL DEFAULT 'out',
  author TEXT DEFAULT '', contact TEXT DEFAULT '',
  body TEXT NOT NULL, kind TEXT DEFAULT 'text', ref_id TEXT DEFAULT '',
  created_at TEXT NOT NULL, is_sample INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  salt TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'agent',
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  entity TEXT NOT NULL, entity_id TEXT NOT NULL, field TEXT DEFAULT '',
  old TEXT DEFAULT '', new TEXT DEFAULT '', author TEXT DEFAULT '',
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS contacts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  role TEXT NOT NULL DEFAULT 'client' CHECK(role IN ('client','team')),
  email TEXT DEFAULT '', organization TEXT DEFAULT '',
  phone TEXT DEFAULT '',
  phone_verified INTEGER NOT NULL DEFAULT 0,
  whatsapp_enabled INTEGER NOT NULL DEFAULT 0,
  preferred_channel TEXT NOT NULL DEFAULT 'trazadata'
    CHECK(preferred_channel IN ('whatsapp','trazadata','ambos')),
  consent_at TEXT DEFAULT '', consent_source TEXT DEFAULT '',
  created_at TEXT NOT NULL);
"""

# ---------------------------------------------------------------------------
# Tema y estilos.
# ---------------------------------------------------------------------------
LIGHT = {
    "bg": "#F5F7FA", "surface": "#FFFFFF", "surface2": "#F2F4F7", "border": "#EAECF0",
    "border-strong": "#D0D5DD", "focus": "#12B76A",
    "shadow": "0 1px 2px rgba(16,24,40,.04), 0 4px 12px rgba(16,24,40,.06)",
    "shadow-lg": "0 8px 24px rgba(16,24,40,.08)",
    "text": "#1D2939", "muted-fg": "#667085",
    "accent": "#12B76A", "accent-soft": "#ECFDF3", "accent-dark": "#039855",
    "red": "#F04438", "yellow": "#F79009", "blue": "#2E90FA", "green": "#12B76A", "gray": "#667085",
    "purple": "#6941C6", "indigo": "#5B4FE0", "danger-bg": "#FEE4E2", "danger-fg": "#912018",
}
DARK = {
    "bg": "#0E1116", "surface": "#161B22", "surface2": "#1C222B", "border": "rgba(255,255,255,.08)",
    "border-strong": "rgba(255,255,255,.16)", "focus": "#3DDC97",
    "shadow": "0 1px 2px rgba(0,0,0,.35), 0 4px 12px rgba(0,0,0,.4)",
    "shadow-lg": "0 8px 24px rgba(0,0,0,.5)",
    "text": "#E6EDF3", "muted-fg": "#9BA7B4",
    "accent": "#3DDC97", "accent-soft": "#0F2A1F", "accent-dark": "#12B76A",
    "red": "#F97066", "yellow": "#FDB022", "blue": "#84ADFF", "green": "#47CD89", "gray": "#98A2B3",
    "purple": "#B692F6", "indigo": "#9AA6FF", "danger-bg": "#55160C", "danger-fg": "#FDA29B",
}

STATIC_CSS = """
/* Contenedor principal */
/* ===== Márgenes de la página Ticket ===== */
.block-container {
    padding-top: 1.5rem !important;
    padding-bottom: 1.5rem !important;
    padding-left: 1rem !important;
    padding-right: 1rem !important;
    max-width: 100% !important;
}
.page-title { margin-top: 0; margin-bottom: .5rem; }
.muted{color:var(--ops-muted-fg);font-size:.85rem}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap}
/* ---------- Layout dashboard estilo referencia ---------- */
.dash-row{display:grid;gap:16px;margin-bottom:16px}
.dash-row.cols-4{grid-template-columns:repeat(4,minmax(0,1fr))}
.dash-row.cols-65-35{grid-template-columns:minmax(0,1.85fr) minmax(0,1fr)}
.dash-row.cols-50-50{grid-template-columns:repeat(2,minmax(0,1fr))}
@media (max-width:1100px){
  .dash-row.cols-4{grid-template-columns:repeat(2,minmax(0,1fr))}
  .dash-row.cols-65-35,.dash-row.cols-50-50{grid-template-columns:1fr}
}
@media (max-width:640px){
  .dash-row.cols-4{grid-template-columns:1fr}
}

/* Card base compartida */
.dash-card{background:var(--ops-surface);border:1px solid var(--ops-border);border-radius:12px;
 padding:20px 22px;box-shadow:var(--ops-shadow);height:100%}
.dash-card-h{display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;gap:10px}
.dash-card-title{font-weight:700;font-size:1rem;color:var(--ops-text);margin:0}

/* KPI con micro-trend */
.kpi-card{background:var(--ops-surface);border:1px solid var(--ops-border);border-radius:12px;
 padding:18px 20px;box-shadow:var(--ops-shadow);height:100%}
.kpi-title{font-size:.82rem;font-weight:600;color:var(--ops-muted-fg);margin-bottom:8px}
.kpi-value{font-size:1.85rem;font-weight:800;color:var(--ops-text);letter-spacing:-.02em;line-height:1.05}
.kpi-trend{display:inline-flex;align-items:center;gap:6px;font-size:.75rem;font-weight:600;
 margin-top:8px;padding:2px 8px;border-radius:999px}
.kpi-trend.down{color:#B42318;background:#FEE4E2}
.kpi-trend.up{color:#05603A;background:#D1FADF}
.kpi-trend.flat{color:#475467;background:#EAECF0}
.kpi-compare{font-size:.72rem;color:var(--ops-muted-fg);margin-top:6px}
.kpi-row{display:flex;align-items:baseline;gap:10px}
.kpi-row .kpi-trend{margin-top:0}
.st-key-hub_more [data-testid="stIconMaterial"]{display:none !important}
.st-key-hub_more button{padding:0 10px !important;min-height:38px !important}
/* Dashboard compacto (referencia) */
.kpi-card{padding:14px 16px;border-radius:12px}
.kpi-title{font-size:.78rem;margin-bottom:6px}
.kpi-value{font-size:1.55rem}
.kpi-trend{font-size:.68rem;padding:1px 7px}
.kpi-compare{font-size:.68rem;margin-top:4px}
.side-metric{padding:5px 0 5px 12px;margin-bottom:10px}
.side-metric .sm-value{font-size:1.3rem}
.side-metric .sm-label{font-size:.74rem;display:flex;align-items:center;gap:6px}
.lg-dot{width:8px;height:8px;border-radius:2px;display:inline-block;flex:none}
.lg-list{display:flex;flex-direction:column;gap:7px;padding-top:6px}
.lg-row{display:flex;align-items:center;gap:8px;font-size:.78rem;color:var(--ops-text)}
.lg-row .lg-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lg-row b{font-weight:600;color:var(--ops-muted-fg)}
.lg-total{font-size:.78rem;color:var(--ops-muted-fg);margin-bottom:6px}
.lg-total b{color:var(--ops-text);font-size:.95rem}
/* Dashboard operativo */
.wk-table{display:flex;flex-direction:column}
.wk-row{display:grid;grid-template-columns:34px 58px minmax(0,1fr) auto;gap:8px;
 align-items:center;padding:7px 0;border-bottom:1px solid var(--ops-border,#EAECF0)}
.wk-row:last-child{border-bottom:none}
.wk-days{font-size:.68rem;font-weight:700;color:#912018;background:#FEE4E2;
 border-radius:6px;padding:1px 0;text-align:center}
.wk-kind{font-size:.7rem;color:var(--ops-muted-fg,#667085)}
.wk-title{font-size:.78rem;color:var(--ops-text,#1D2939);overflow:hidden;
 text-overflow:ellipsis;white-space:nowrap}
.wk-who{font-size:.7rem;color:var(--ops-muted-fg,#667085);white-space:nowrap}
.wk-empty{font-size:.8rem;color:var(--ops-muted-fg,#667085);padding:10px 0}
.wk-foot{font-size:.7rem;color:var(--ops-muted-fg,#667085);margin-top:8px}
.lg-inline{display:flex;gap:14px;font-size:.72rem;color:var(--ops-muted-fg,#667085);
 margin:-2px 0 6px}
.lg-inline span{display:inline-flex;align-items:center;gap:5px}
.lg-inline i{width:8px;height:8px;border-radius:2px;display:inline-block}
/* ===== Ticket Workspace: hilo y composer ===== */
.tw-thread{display:flex;flex-direction:column;gap:10px;padding:16px 18px}
.tw-b{max-width:80%;border-radius:12px;padding:9px 12px;font-size:.86rem;line-height:1.42;
 color:var(--ops-text);word-break:break-word}
.tw-b.int{background:var(--ops-surface2);border:1px dashed var(--ops-border);align-self:flex-start}
.tw-b.out{background:var(--ops-accent-soft);border:1px solid #A6F4C5;align-self:flex-end}
.tw-b.in{background:#F2F4F7;border:1px solid var(--ops-border);align-self:flex-start}
.tw-b-head{display:flex;align-items:center;gap:6px;font-size:.67rem;
 color:var(--ops-muted-fg);margin-bottom:3px}
.tw-wa{display:inline-flex;align-items:center;gap:4px;background:#D1FADF;color:#05603A;
 border-radius:999px;padding:0 6px;font-size:.62rem;font-weight:700;letter-spacing:.02em}
.tw-sys-row{display:flex;align-items:center;gap:8px;font-size:.75rem;
 color:var(--ops-muted-fg);padding:2px 0}
.tw-sys-ico{width:22px;height:22px;border-radius:50%;background:var(--ops-surface2);
 display:inline-flex;align-items:center;justify-content:center;font-size:.7rem}
.tw-order{border:1px solid var(--ops-border);border-radius:10px;padding:10px 12px;
 background:var(--ops-surface);font-size:.78rem;max-width:80%}
.tw-order-h{display:flex;align-items:center;justify-content:space-between;gap:10px;
 font-weight:700;margin-bottom:6px}
.tw-order-r{display:flex;justify-content:space-between;color:var(--ops-muted-fg);padding:1px 0}
.tw-order-r span:last-child{color:var(--ops-text)}
.tw-composer{border-top:1px solid var(--ops-border);padding:12px 16px;
 background:var(--ops-surface);border-radius:0 0 12px 12px}
[class*="st-key-tw_thread_"]{
    max-height:clamp(200px, calc(100vh - 470px), 520px);min-height:180px;
    overflow-y:auto !important;border:1px solid var(--ops-border,#EAECF0);
    border-radius:12px;background:var(--ops-surface,#fff);padding:0 !important;
}

.tw-msg{display:flex;gap:12px;padding:16px 20px;border-bottom:1px solid var(--ops-border,#EAECF0)}
.tw-msg:last-child{border-bottom:none}
.tw-av{width:28px;height:28px;border-radius:50%;flex:none;background:var(--ops-accent-soft,#ECFDF3);
 color:var(--ops-accent-dark,#039855);font-size:.62rem;font-weight:700;
 display:inline-flex;align-items:center;justify-content:center}
.tw-msg-body{min-width:0;flex:1}
.tw-meta{display:flex;align-items:center;gap:6px;font-size:.72rem;
 color:var(--ops-muted-fg,#667085);margin-bottom:3px;flex-wrap:wrap}
.tw-meta b{color:var(--ops-text,#1D2939);font-size:.8rem;font-weight:600}
.tw-text{font-size:.86rem;line-height:1.55;color:var(--ops-text,#1D2939);white-space:pre-wrap;max-width:72ch}
.tw-chip{display:inline-flex;align-items:center;gap:4px;border-radius:999px;padding:0 7px;
 font-size:.63rem;font-weight:700;line-height:1.6}
.tw-chip.wa{background:#D1FADF;color:#05603A}
.tw-chip.tc{background:#DCE7FE;color:#1D3A8A}
.tw-chip.int{background:#EAECF0;color:#344054}
.tw-msg.note{background:var(--ops-surface2,#F2F4F7)}
.tw-sub{font-size:.74rem;color:var(--ops-muted-fg,#667085);padding:2px 16px 8px 16px}
[class*="st-key-tw_compose_"]{
    border:1px solid var(--ops-border,#EAECF0);border-radius:12px;
    background:var(--ops-surface,#fff);padding:12px 14px 10px 14px;
}
[class*="st-key-tw_compose_"] [data-testid="stHorizontalBlock"]{gap:10px}
.tw-msg{padding:10px 16px}
[class*="st-key-tw_thread_"]{scrollbar-width:thin;
  scrollbar-color:var(--ops-border-strong,#D0D5DD) transparent}
[class*="st-key-tw_thread_"]::-webkit-scrollbar{width:6px}
[class*="st-key-tw_thread_"]::-webkit-scrollbar-thumb{
  background:var(--ops-border-strong,#D0D5DD);border-radius:3px}
[class*="st-key-tw_thread_"]::-webkit-scrollbar-track{background:transparent}

.tw-order{padding:9px 11px}


.tw-reply{font-size:.72rem;color:var(--ops-muted-fg);margin-bottom:6px;line-height:1.35}


.senti-item{padding:10px}
.senti-val{font-size:1.1rem}
.senti-grid{gap:10px}
.dash-card-title{font-size:.95rem;margin-bottom:8px}
.kpi-card{box-shadow:none}

/* Métricas laterales del chart grande */
.side-metric{padding:10px 0;border-left:3px solid var(--ops-indigo);padding-left:12px;margin-bottom:12px}
.side-metric.alt{border-left-color:var(--ops-purple)}
.side-metric .sm-label{font-size:.78rem;color:var(--ops-muted-fg);font-weight:600}
.side-metric .sm-value{font-size:1.5rem;font-weight:800;color:var(--ops-text);letter-spacing:-.01em}

/* Gauge semicircular */
.gauge-wrap{display:flex;justify-content:center;margin:6px 0 2px}
.gauge-center{text-align:center;margin-top:-38px;position:relative;z-index:2}
.gauge-center .gc-label{font-size:.75rem;color:var(--ops-muted-fg);font-weight:600}
.gauge-center .gc-value{font-size:2rem;font-weight:800;color:var(--ops-text);letter-spacing:-.02em}

/* Sentiment grid */
.senti-grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.senti-item{padding:14px;border:1px solid var(--ops-border);border-radius:10px;background:var(--ops-surface2)}
.senti-row{display:flex;align-items:center;gap:10px;margin-bottom:8px}
.senti-ico{width:30px;height:30px;border-radius:50%;display:flex;align-items:center;justify-content:center;
 font-size:.95rem}
.senti-ico.pos{background:#D1FADF;color:#05603A}
.senti-ico.neu{background:#FEF0C7;color:#B54708}
.senti-ico.neg{background:#FEE4E2;color:#912018}
.senti-val{font-size:1.35rem;font-weight:800;color:var(--ops-text)}
.senti-label{font-size:.78rem;color:var(--ops-muted-fg);font-weight:600}
.senti-bar{height:6px;border-radius:3px;background:var(--ops-border);overflow:hidden;margin-top:6px}
.senti-bar > span{display:block;height:100%;border-radius:3px}

/* Header de página con acciones a la derecha */
.page-header{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:20px}
.page-title{font-size:1.6rem;font-weight:800;color:var(--ops-text);margin:0;letter-spacing:-.01em}

/* ---------- Sidebar compacto ---------- */
section[data-testid="stSidebar"]{background:var(--ops-surface);border-right:1px solid var(--ops-border)}
section[data-testid="stSidebar"] > div{padding-top:1.1rem}
.brand{display:flex;align-items:center;gap:10px;padding:0 4px 14px 4px;margin-bottom:6px;
 border-bottom:1px solid var(--ops-border)}
.brand-logo{width:34px;height:34px;border-radius:10px;display:flex;align-items:center;justify-content:center;
 background:linear-gradient(135deg,var(--ops-accent),var(--ops-accent-dark));color:#fff;font-weight:800;font-size:1.05rem}
.brand-name{font-weight:800;font-size:1.02rem;line-height:1.1;color:var(--ops-text)}
.brand-sub{font-size:.72rem;color:var(--ops-muted-fg);letter-spacing:.02em}
.nav-section{font-size:.68rem;letter-spacing:.14em;font-weight:700;color:var(--ops-muted-fg);
 padding:14px 6px 6px 6px;text-transform:uppercase}
.nav-item{display:flex;align-items:center;gap:12px;padding:9px 12px;border-radius:10px;margin:2px 0;
 color:var(--ops-text);font-size:.94rem;font-weight:600;text-decoration:none;cursor:pointer;
 transition:background .12s ease, color .12s ease}
.nav-item:hover{background:var(--ops-surface2)}
.nav-item .nav-ico{width:26px;height:26px;border-radius:8px;display:flex;align-items:center;justify-content:center;
 background:var(--ops-surface2);color:var(--ops-muted-fg);font-size:.85rem}
.nav-item.active{background:var(--ops-accent-soft);color:var(--ops-accent-dark)}
.nav-item.active .nav-ico{background:var(--ops-accent);color:#fff}
.user-card{display:flex;align-items:center;gap:10px;padding:10px;border-radius:12px;margin-top:14px;
 background:var(--ops-surface2);border:1px solid var(--ops-border)}
.user-avatar{width:34px;height:34px;border-radius:50%;display:flex;align-items:center;justify-content:center;
 background:var(--ops-accent);color:#fff;font-weight:700;font-size:.85rem}
.user-name{font-weight:700;font-size:.9rem;line-height:1.15;color:var(--ops-text)}
.user-role{font-size:.75rem;color:var(--ops-muted-fg)}

/* Selector de sección interna del sidebar (segmented_control) más compacto */
section[data-testid="stSidebar"] .stSegmentedControl label{font-size:.82rem}
section[data-testid="stSidebar"] div[data-baseweb="select"] > div{min-height:38px;border-radius:10px}

/* ---------- Header de página ---------- */
.page-title{font-size:1.7rem;font-weight:800;letter-spacing:-.01em;color:var(--ops-text);margin:0}
.page-sub{color:var(--ops-muted-fg);font-size:.9rem;margin-top:2px}

/* ---------- Badges píldora ---------- */
.badge{display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:999px;
 font-size:.74rem;font-weight:600;white-space:nowrap;line-height:1.55;border:1px solid transparent}
.badge-dot{width:6px;height:6px;border-radius:50%}

/* ---------- KPI cards ---------- */
.kpi{background:var(--ops-surface);border:1px solid var(--ops-border);border-radius:16px;
 padding:18px 20px;box-shadow:var(--ops-shadow);height:100%}
.kpi-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}
.kpi-ico{width:36px;height:36px;border-radius:10px;display:flex;align-items:center;justify-content:center;
 font-size:.95rem;background:var(--ops-accent-soft);color:var(--ops-accent-dark)}
.kpi-n{font-size:2.1rem;font-weight:800;line-height:1;color:var(--ops-text);letter-spacing:-.02em}
.kpi-l{font-weight:600;font-size:.88rem;color:var(--ops-text);margin-top:6px}
.kpi-s{font-size:.78rem;color:var(--ops-muted-fg);margin-top:2px}

/* ---------- Tabla ---------- */
.ops-scroll{overflow-x:auto;border:1px solid var(--ops-border);border-radius:14px;background:var(--ops-surface);
 box-shadow:var(--ops-shadow)}
.ops-table{width:100%;border-collapse:separate;border-spacing:0;font-size:.9rem}
.ops-table th{text-align:left;padding:11px 14px;border-bottom:1px solid var(--ops-border);
 font-size:.75rem;font-weight:600;letter-spacing:.03em;text-transform:uppercase;color:var(--ops-muted-fg);
 background:var(--ops-surface);white-space:nowrap}
.ops-table th.sorted{color:var(--ops-accent-dark)}
.ops-table td{padding:13px 14px;border-bottom:1px solid var(--ops-border);vertical-align:middle;
 color:var(--ops-text)}
.ops-table tr:last-child td{border-bottom:none}
.ops-table tbody tr:hover td{background:var(--ops-surface2)}
.ops-table th:first-child,.ops-table td:first-child{position:sticky;left:0;z-index:1;background:var(--ops-surface);
 min-width:230px}
.ops-table tbody tr:hover td:first-child{background:var(--ops-surface2)}
.ops-table tr.passive td:first-child{border-left:3px solid var(--ops-purple)}
.ops-table tr.activerow td:first-child{border-left:3px solid var(--ops-accent)}

/* ---------- Timeline ---------- */
ol.tl{display:flex;list-style:none;padding:0;margin:10px 0 4px}
ol.tl li{flex:1;text-align:center;position:relative;font-size:.86rem}
ol.tl li:before{content:"";position:absolute;top:11px;left:-50%;width:100%;height:2px;background:var(--ops-border)}
ol.tl li:first-child:before{display:none}
.tl-dot{position:relative;z-index:1;width:20px;height:20px;border-radius:50%;margin:0 auto 6px;border:3px solid}
.tl-name{font-weight:600;color:var(--ops-text)}

/* ---------- Chips / notas / calendario ---------- */
.chip{display:block;color:#fff;border-radius:8px;padding:2px 8px;margin:3px 0;font-size:.75rem;font-weight:600}
.cal-bar{height:4px;border-radius:3px;margin-bottom:4px}
.cal-note{font-size:.75rem;margin-top:4px}
.note{border-left:3px solid var(--ops-accent);background:var(--ops-surface2);border-radius:8px;
 padding:8px 12px;margin:8px 0;font-size:.9rem}
.legend span{margin-right:16px;font-size:.83rem;display:inline-block;margin-bottom:4px}

/* ---------- Botones y formularios ---------- */
.stButton button,.stDownloadButton button,.stFormSubmitButton button{min-height:42px;padding:.35rem 1rem;
 font-weight:600;border-radius:10px;border:1px solid var(--ops-border-strong);transition:all .12s ease}
.stButton button:hover,.stDownloadButton button:hover{border-color:var(--ops-accent);color:var(--ops-accent-dark)}
/* Primario verde */
.stButton button[kind="primary"],.stFormSubmitButton button[kind="primary"],
button[data-testid="stBaseButton-primary"],button[data-testid="stBaseButton-primaryFormSubmit"]{
 background:var(--ops-accent);border-color:var(--ops-accent);color:#fff}
.stButton button[kind="primary"]:hover,.stFormSubmitButton button[kind="primary"]:hover{
 background:var(--ops-accent-dark);border-color:var(--ops-accent-dark);color:#fff}
.stTextInput input,.stNumberInput input,.stDateInput input,.stTimeInput input{min-height:42px;font-size:.95rem;
 border-radius:10px}
.stTextArea textarea{font-size:.95rem;border-radius:10px}
.stTabs [role="tab"],.stRadio label,.stCheckbox label{min-height:40px}
.stFormSubmitButton{display:flex;justify-content:flex-end}
[class*="st-key-danger"] button{background:var(--ops-danger-bg);color:var(--ops-danger-fg);
 border:1px solid var(--ops-red)}
.st-key-cal_grid .stButton button{width:100%}
/* Expanders y contenedores con borde */
div[data-testid="stExpander"]{border:1px solid var(--ops-border);border-radius:14px;background:var(--ops-surface)}
div[data-testid="stExpander"] summary{padding:10px 14px;font-weight:600}
div[data-testid="stVerticalBlockBorderWrapper"]{border-radius:14px}
/* Foco accesible */
button:focus-visible,input:focus-visible,textarea:focus-visible,select:focus-visible,a:focus-visible,
[role="tab"]:focus-visible,[role="radio"]:focus-visible,[tabindex="0"]:focus-visible{
 outline:3px solid var(--ops-focus)!important;outline-offset:2px}

@media (max-width:1024px){
 .block-container{padding-left:1rem;padding-right:1rem}
 section[data-testid="stSidebar"]{min-width:230px!important;max-width:250px!important;width:240px!important}
 .kpi-n{font-size:1.8rem}
 .ops-table th:first-child,.ops-table td:first-child{min-width:190px}
}
@media (max-width:640px){
 ol.tl{flex-direction:column;align-items:flex-start}
 ol.tl li{text-align:left;display:flex;gap:10px;padding:6px 0}
 ol.tl li:before{display:none}
 .tl-dot{margin:0;flex:none}
}

/* =========================================================
   Notification panel (estilo modal flotante de la referencia)
   ========================================================= */
.notif-dialog .stDialog, div[role="dialog"]{border-radius:14px}

.notif-shell{background:var(--ops-surface);border-radius:12px;
 display:flex;flex-direction:column;max-height:min(78vh,720px);
 overflow:hidden;position:relative;box-shadow:var(--ops-shadow-lg)}

/* Header sticky dentro del panel */
.notif-header{position:sticky;top:0;z-index:5;background:var(--ops-surface);
 padding:18px 20px 10px 20px;border-bottom:1px solid var(--ops-border);
 display:flex;align-items:center;justify-content:space-between;gap:12px}
.notif-title{font-size:1.2rem;font-weight:800;color:var(--ops-text);margin:0;letter-spacing:-.01em}
.notif-h-actions{display:flex;gap:6px}
.notif-h-actions .ico{width:32px;height:32px;border-radius:8px;border:1px solid var(--ops-border);
 display:flex;align-items:center;justify-content:center;color:var(--ops-muted-fg);
 background:var(--ops-surface);font-size:.9rem;line-height:1}

/* Toolbar: Filters a la izquierda, Mark all as read a la derecha */
.notif-toolbar{display:flex;justify-content:space-between;align-items:center;
 padding:10px 20px;border-bottom:1px solid var(--ops-border);gap:8px;background:var(--ops-surface)}
.notif-chip{display:inline-flex;align-items:center;gap:6px;padding:5px 10px;border-radius:8px;
 background:var(--ops-surface2);color:var(--ops-text);font-size:.8rem;font-weight:600;
 border:1px solid var(--ops-border)}

/* Divisor de fecha centrado con líneas finas a ambos lados */
.notif-date{display:flex;align-items:center;gap:10px;padding:14px 20px 6px 20px;
 color:var(--ops-muted-fg);font-size:.75rem;font-weight:600;letter-spacing:.02em}
.notif-date:before,.notif-date:after{content:"";flex:1;height:1px;background:var(--ops-border)}

/* Lista scrollable */
.notif-list{overflow-y:auto;flex:1 1 auto;padding:0}

/* Fila de notificación: barra | avatar | contenido | dot */
.notif-row{display:grid;grid-template-columns:3px 38px 1fr 10px;gap:12px;
 padding:14px 20px 14px 12px;border-bottom:1px solid var(--ops-border);
 position:relative;transition:background .12s ease;align-items:start}
.notif-row:hover{background:var(--ops-surface2)}
.notif-row:last-child{border-bottom:none}

.notif-accent{width:3px;border-radius:2px;background:transparent;align-self:stretch;min-height:34px}
.notif-row.unread .notif-accent{background:var(--ops-accent)}

.notif-avatar{width:38px;height:38px;border-radius:50%;display:flex;align-items:center;
 justify-content:center;font-weight:700;font-size:.85rem;color:#fff;
 background:linear-gradient(135deg,var(--ops-indigo),var(--ops-purple));flex:none}

.notif-content{min-width:0}
.notif-line1{font-size:.9rem;color:var(--ops-text);line-height:1.35}
.notif-row.unread .notif-line1 .who{font-weight:700}
.notif-line1 .who{font-weight:600}
.notif-line2{margin-top:2px;font-weight:700;font-size:.88rem;color:var(--ops-text);
 overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.notif-line3{margin-top:3px;font-size:.82rem;color:var(--ops-muted-fg);
 overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.notif-line4{margin-top:6px;display:flex;align-items:center;gap:10px;font-size:.75rem;
 color:var(--ops-muted-fg)}
.notif-line4 .link{color:var(--ops-accent-dark);font-weight:600;text-decoration:none;cursor:pointer}
.notif-line4 .link:hover{text-decoration:underline}

/* Tag de estado tipo píldora claro */
.notif-tag{display:inline-block;padding:2px 8px;border-radius:999px;
 background:var(--ops-surface2);color:var(--ops-text);font-size:.72rem;font-weight:600;
 border:1px solid var(--ops-border);margin-left:6px;vertical-align:1px}

/* Dot de no leído a la derecha */
.notif-dot{width:8px;height:8px;border-radius:50%;background:var(--ops-red);
 align-self:center;justify-self:end}

/* Fade inferior sutil para indicar scroll */
.notif-fade{position:sticky;bottom:0;height:36px;margin-top:-36px;pointer-events:none;
 background:linear-gradient(to bottom,transparent,var(--ops-surface))}

/* Empty state */
.notif-empty{padding:40px 20px;text-align:center;color:var(--ops-muted-fg);font-size:.9rem}

/* Responsive: panel a pantalla completa en móvil */
@media (max-width:640px){
  .notif-shell{border-radius:0;max-height:calc(100vh - 24px)}
  .notif-header{padding:14px 14px 8px 14px}
  .notif-toolbar{padding:8px 14px}
  .notif-row{padding:12px 14px 12px 8px}

  }

/* =========================================================
   TICKET WORKSPACE LAYOUT (Step 1)
   ========================================================= */
.ticket-workspace-bg {
    background-color: var(--ops-surface2);
    padding: 16px;
    border-radius: 12px;
    margin-top: -10px;
}
.ticket-header {
    background: var(--ops-surface);
    border-radius: 12px 12px 0 0;
    padding: 16px 20px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    border-bottom: 1px solid var(--ops-border);
}
.ticket-header-left {
    display: flex;
    align-items: center;
    gap: 12px;
}
.ticket-id {
    font-size: 1.1rem;
    font-weight: 700;
    color: var(--ops-text);
}
.ticket-subject {
    font-size: 1.1rem;
    color: var(--ops-muted-fg);
    font-weight: 400;
}
.ticket-tabs {
    background: var(--ops-surface);
    padding: 0 20px;
    display: flex;
    gap: 24px;
    border-bottom: 1px solid var(--ops-border);
}
.tab-item {
    padding: 12px 0;
    font-weight: 600;
    font-size: 0.9rem;
    color: var(--ops-muted-fg);
    cursor: pointer;
    border-bottom: 2px solid transparent;
    margin-bottom: -1px;
}
.tab-item.active {
    color: var(--ops-text);
    border-bottom-color: var(--ops-accent);
}
.ticket-body {
    display: flex;
    /* Dynamically calculate height: 100vh minus the header, tabs, and page padding */
    height: calc(100vh - 220px); 
    min-height: 500px;
    background: var(--ops-surface);
    border-radius: 0 0 12px 12px;
    border: 1px solid var(--ops-border);
    border-top: none;
    overflow: hidden; /* Prevents the outer body from scrolling */
}
.ticket-left-panel {
    flex: 7;
    border-right: 1px solid var(--ops-border);
    display: flex;
    flex-direction: column;
    background: var(--ops-surface);
}
.ticket-right-panel {
    flex: 3;
    background: var(--ops-surface);
    padding: 20px;
    overflow-y: auto;
}
.placeholder-msg {
    padding: 20px;
    color: var(--ops-muted-fg);
    font-size: 0.9rem;
    border: 1px dashed var(--ops-border);
    border-radius: 8px;
    margin: 20px;
    text-align: center;
}

}

/* =========================================================
   TICKET CONVERSATION THREAD (Step 2)
   ========================================================= */
.chat-container {
    display: flex;
    flex-direction: column;
    gap: 16px;
    padding: 20px;
    overflow-y: auto;
    height: 100%;
}
.chat-msg-row {
    display: flex;
    gap: 12px;
    align-items: flex-start;
    max-width: 85%;
}
.chat-msg-row.customer {
    align-self: flex-start;
}
.chat-msg-row.agent {
    align-self: flex-end;
    flex-direction: row-reverse;
}
.chat-avatar {
    width: 36px;
    height: 36px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 700;
    font-size: 0.85rem;
    color: white;
    flex-shrink: 0;
}
.chat-avatar.customer { background: #FDB022; }
.chat-avatar.agent { background: #12B76A; }
.chat-bubble-wrapper {
    display: flex;
    flex-direction: column;
}
.chat-msg-row.agent .chat-bubble-wrapper { align-items: flex-end; }
.chat-meta {
    font-size: 0.75rem;
    color: var(--ops-muted-fg);
    margin-bottom: 4px;
    display: flex;
    align-items: center;
    gap: 6px;
}
.chat-bubble {
    background: var(--ops-surface2);
    padding: 12px 16px;
    border-radius: 12px;
    border-top-left-radius: 2px;
    font-size: 0.9rem;
    color: var(--ops-text);
    line-height: 1.4;
}
.chat-msg-row.agent .chat-bubble {
    background: var(--ops-accent-soft);
    border-top-left-radius: 12px;
    border-top-right-radius: 2px;
}
/* System Events */
.sys-event {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 8px 20px;
    font-size: 0.8rem;
    color: var(--ops-muted-fg);
    border-bottom: 1px solid var(--ops-border);
    background: var(--ops-surface);
}
.sys-event-icon {
    width: 24px;
    height: 24px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    background: var(--ops-surface2);
    font-size: 0.7rem;
}
.sys-event b { color: var(--ops-text); }

/* Rich Text Editor Placeholder */
.editor-container {
    border-top: 1px solid var(--ops-border);
    padding: 16px 20px;
    background: var(--ops-surface);
}
.editor-toolbar {
    display: flex;
    gap: 12px;
    margin-bottom: 8px;
    color: var(--ops-muted-fg);
    font-size: 1rem;
}
.editor-input {
    min-height: 60px;
    border: 1px solid var(--ops-border);
    border-radius: 8px;
    padding: 10px;
    font-size: 0.9rem;
    color: var(--ops-text);
    background: var(--ops-surface);
}
.editor-footer {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-top: 8px;
}

/* =========================================================
   TICKET WORKSPACE LAYOUT (Revised for Streamlit Columns)
   ========================================================= */
/* Target the left column of the workspace using the anchor */
div[data-testid="column"]:has(#left-panel-anchor) {
    padding: 0 !important;
    border-right: 1px solid var(--ops-border);
}
/* Make the left column a flex container that fills the available height */
div[data-testid="column"]:has(#left-panel-anchor) > div[data-testid="stVerticalBlock"] {
    display: flex;
    flex-direction: column;
    height: calc(100vh - 220px);
    min-height: 500px;
    overflow: hidden; /* Prevents outer scroll */
}

/* Target the right column */
div[data-testid="column"]:has(#right-panel-anchor) {
    padding: 20px !important;
    background: var(--ops-surface);
    height: calc(100vh - 220px);
    min-height: 500px;
    overflow-y: auto;
}

/* The chat area fills the space and scrolls only if needed */
#chat-scroll-area {
    flex: 1;
    overflow-y: auto;
    padding: 20px;
    display: flex;
    flex-direction: column;
    gap: 16px;
}

/* The editor is fixed at the bottom */
#editor-bottom {
    flex-shrink: 0;
    border-top: 1px solid var(--ops-border);
    padding: 16px 20px;
    background: var(--ops-surface);
}

/* Fix the system events to stretch full width inside the flex container */
.sys-event {
    margin: 0 -20px; /* Stretch to the edges of the padding */
    padding: 8px 20px;
}

/* =========================================================
   TICKET RIGHT PANEL (Step 3)
   ========================================================= */
.right-section {
    margin-bottom: 24px;
}
.right-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 10px;
}
.right-title {
    font-size: 0.85rem;
    font-weight: 600;
    color: var(--ops-text);
}
.right-action {
    font-size: 0.75rem;
    color: var(--ops-muted-fg);
    cursor: pointer;
}

/* Agent Card */
.agent-card {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 8px 12px;
    border: 1px solid var(--ops-border);
    border-radius: 8px;
    background: var(--ops-surface);
    margin-bottom: 8px;
}
.agent-info {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 0.85rem;
    font-weight: 600;
    color: var(--ops-text);
}
.agent-avatar {
    width: 24px;
    height: 24px;
    border-radius: 50%;
    background: var(--ops-surface2);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 0.65rem;
    color: var(--ops-muted-fg);
}
.btn-transfer {
    background: transparent;
    border: none;
    color: var(--ops-green);
    font-size: 0.8rem;
    font-weight: 600;
    cursor: pointer;
}

/* Dropdown / Input mimic */
.right-input {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 8px 12px;
    border: 1px solid var(--ops-border);
    border-radius: 6px;
    font-size: 0.85rem;
    color: var(--ops-muted-fg);
    background: var(--ops-surface);
    margin-bottom: 12px;
    cursor: pointer;
}

/* Integration Card */
.integration-card {
    border: 1px solid var(--ops-border);
    border-radius: 8px;
    padding: 16px;
    background: var(--ops-surface);
}
.integration-header {
    display: flex;
    align-items: center;
    gap: 8px;
    font-weight: 700;
    font-size: 0.95rem;
    color: var(--ops-text);
    margin-bottom: 12px;
}
.integration-title {
    font-size: 0.8rem;
    color: var(--ops-muted-fg);
    margin-bottom: 4px;
}
.integration-value {
    font-size: 1.1rem;
    font-weight: 700;
    color: var(--ops-text);
    margin-bottom: 12px;
    display: flex;
    justify-content: space-between;
    align-items: center;
}

/* Progress Stepper */
.stepper {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 16px;
    position: relative;
}
.stepper::before {
    content: '';
    position: absolute;
    top: 10px;
    left: 0;
    right: 0;
    height: 2px;
    background: var(--ops-border);
    z-index: 1;
}
.step {
    position: relative;
    z-index: 2;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    font-size: 0.7rem;
    color: var(--ops-muted-fg);
    background: var(--ops-surface);
    padding: 0 4px;
}
.step-dot {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: var(--ops-border);
}
.step.active .step-dot {
    background: var(--ops-green);
}
.step.active {
    color: var(--ops-text);
    font-weight: 600;
}

/* =========================================================
   NOTIFICATION MODAL (Matching Reference Image)
   ========================================================= */
.notif-modal-wrapper {
    background: #FFFFFF;
    border-radius: 16px;
    box-shadow: 0 12px 32px rgba(16, 24, 40, 0.15);
    border: 1px solid #EAECF0;
    display: flex;
    flex-direction: column;
    max-height: 80vh;
    overflow: hidden;
    margin: 20px auto;
    max-width: 600px;
}
.notif-modal-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 20px 24px 12px 24px;
}
.notif-modal-title {
    font-size: 1.25rem;
    font-weight: 700;
    color: #1D2939;
    margin: 0;
}
.notif-modal-actions {
    display: flex;
    gap: 12px;
    color: #667085;
}
.notif-modal-actions span {
    cursor: pointer;
    font-size: 1.1rem;
}
.notif-modal-toolbar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 0 24px 16px 24px;
    border-bottom: 1px solid #EAECF0;
}
.btn-filter {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 0.85rem;
    font-weight: 600;
    color: #344054;
    cursor: pointer;
}
.btn-mark-read {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 0.85rem;
    font-weight: 600;
    color: #344054;
    border: 1px solid #D0D5DD;
    padding: 6px 12px;
    border-radius: 8px;
    background: #FFFFFF;
    cursor: pointer;
    transition: all 0.2s;
}
.btn-mark-read:hover {
    background: #F9FAFB;
    border-color: #98A2B3;
}
.notif-scroll-area {
    overflow-y: auto;
    padding: 0;
    flex: 1;
}
.notif-date-separator {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 16px 24px 8px 24px;
    color: #98A2B3;
    font-size: 0.75rem;
    font-weight: 500;
}
.notif-date-separator::before,
.notif-date-separator::after {
    content: '';
    flex: 1;
    height: 1px;
    background: #EAECF0;
}
.notif-item {
    display: flex;
    gap: 16px;
    padding: 16px 24px;
    border-bottom: 1px solid #F2F4F7;
    position: relative;
    transition: background 0.2s;
}
.notif-item:hover {
    background: #F9FAFB;
}
.notif-item:last-child {
    border-bottom: none;
}
.notif-item-avatar {
    width: 40px;
    height: 40px;
    border-radius: 50%;
    object-fit: cover;
    flex-shrink: 0;
}
.notif-item-content {
    flex: 1;
    min-width: 0;
}
.notif-item-text {
    font-size: 0.85rem;
    color: #475467;
    line-height: 1.4;
}
.notif-item-text .user-name {
    font-weight: 700;
    color: #1D2939;
}
.notif-item-text .ticket-link {
    font-weight: 600;
    color: #1D2939;
}
.notif-item-snippet {
    font-size: 0.8rem;
    color: #667085;
    margin-top: 4px;
    line-height: 1.4;
}
.notif-item-meta {
    font-size: 0.75rem;
    color: #98A2B3;
    margin-top: 6px;
}
.notif-unread-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #F04438;
    position: absolute;
    right: 24px;
    top: 24px;
}
.notif-tag-pill {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 8px;
    border-radius: 12px;
    font-size: 0.7rem;
    font-weight: 600;
    margin-left: 6px;
    vertical-align: middle;
}
.notif-tag-incident {
    background: #FEF3F2;
    color: #B42318;
    border: 1px solid #FECDCA;
}
.notif-tag-question {
    background: #EFF8FF;
    color: #175CD3;
    border: 1px solid #B2DDFF;
}

/* =========================================================
   NOTIFICATION MODAL V2 (Popup Flotante)
   ========================================================= */
.notif-header-modal {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 0 0 16px 0;
    border-bottom: 1px solid var(--ops-border);
    margin-bottom: 16px;
}
.notif-header-title {
    font-size: 1.3rem;
    font-weight: 700;
    color: var(--ops-text);
}
.notif-filter-bar {
    display: flex;
    gap: 12px;
    margin-bottom: 16px;
    align-items: center;
}
.notif-filter-select {
    flex: 1;
}
.notif-list-container {
    max-height: 60vh;
    overflow-y: auto;
    padding-right: 8px;
}
.notif-item-btn {
    display: flex;
    gap: 16px;
    padding: 16px;
    border-bottom: 1px solid var(--ops-border);
    cursor: pointer;
    border-radius: 8px;
    transition: background 0.2s ease;
    width: 100%;
    text-align: left;
    background: none;
    border-left: none; border-right: none; border-top: none;
    position: relative;
}
.notif-item-btn:hover {
    background: var(--ops-surface2);
}
.notif-item-avatar {
    width: 40px;
    height: 40px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 700;
    font-size: 0.85rem;
    color: white;
    flex-shrink: 0;
}
.notif-item-body {
    flex: 1;
}
.notif-item-text {
    font-size: 0.85rem;
    color: var(--ops-muted-fg);
    line-height: 1.4;
}
.notif-item-text .who { font-weight: 700; color: var(--ops-text); }
.notif-item-text .entity { font-weight: 600; color: var(--ops-blue); }
.notif-item-snippet {
    font-size: 0.8rem;
    color: var(--ops-muted-fg);
    margin-top: 4px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}
.notif-item-meta {
    font-size: 0.72rem;
    color: var(--ops-muted-fg);
    margin-top: 6px;
}
.notif-dot-unread {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: var(--ops-red);
    position: absolute;
    right: 16px;
    top: 20px;
}


/* =========================================================
   SIDEBAR MENU PERSONALIZADO CON BADGE
   ========================================================= */
.sidebar-menu-container {
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding: 8px 0;
    margin-top: 10px;
}
.menu-item {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 10px 12px;
    border-radius: 8px;
    font-size: 0.95rem;
    font-weight: 600;
    color: var(--ops-text);
    cursor: pointer;
    transition: background 0.2s;
    text-decoration: none;
}
.menu-item:hover {
    background: var(--ops-surface2);
}
.menu-item.active {
    background: var(--ops-surface2);
}
.menu-item-icon {
    width: 24px;
    height: 24px;
    border-radius: 50%;
    border: 2px solid var(--ops-border);
    display: flex;
    align-items: center;
    justify-content: center;
}
.menu-item.active .menu-item-icon {
    border-color: var(--ops-red);
    background: var(--ops-red);
}
.menu-item-badge {
    margin-left: auto;
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: var(--ops-red);
    box-shadow: 0 0 0 2px var(--ops-surface); /* Crea un halo alrededor del punto */
}

/* Ajuste para las tarjetas de notificación dentro de iframes */
.notif-item-btn {
    background: transparent;
    transition: background 0.2s ease;
}
.notif-item-btn:hover {
    background: rgba(18, 183, 106, 0.05);
}

/* Botones de navegación dentro del modal de notificaciones */
.notif-item-btn + div[data-testid="stButton"] button {
    background: transparent;
    border: none;
    color: var(--ops-muted-fg);
    font-size: 0.75rem;
    padding: 4px 0;
    min-height: 24px;
    margin-top: -40px;
    position: relative;
    z-index: 2;
    justify-content: flex-end;
}
.notif-item-btn + div[data-testid="stButton"] button:hover {
    color: var(--ops-accent-dark);
    background: transparent;
    border: none;
}

.notif-item-btn {
    cursor: pointer !important;
    transition: all 0.15s ease;
}
.notif-item-btn:hover {
    background: rgba(18, 183, 106, 0.08) !important;
    transform: translateX(2px);
}



/* ===== Tablas de datos reutilizables (Customer, Knowledge Base) ===== */
.data-card {
    border: 1px solid var(--ops-border, #EAECF0); border-radius: 12px;
    background: var(--ops-surface, #fff); overflow: hidden; gap: 0 !important;
}
.data-head {
    background: var(--ops-surface2, #F2F4F7);
    border-bottom: 1px solid var(--ops-border, #EAECF0); padding: 9px 14px !important;
}
.data-row {
    padding: 7px 14px !important;
    border-bottom: 1px solid var(--ops-border, #EAECF0);
    transition: background .12s ease;
}
.data-row:last-child { border-bottom: none; }
.data-row:hover { background: var(--ops-surface2, #F2F4F7); }
.data-card [data-testid="stHorizontalBlock"],
.data-card [data-testid="stMarkdown"] [data-testid="stHorizontalBlock"] {
    gap: 0 !important; align-items: center !important;
}
.data-card [data-testid="stColumn"] { padding: 0 !important; min-width: 0 !important; }
.dt-th {
    font-size: .7rem; font-weight: 600; letter-spacing: .04em;
    text-transform: uppercase; color: var(--ops-muted-fg, #667085); white-space: nowrap;
}
.dt-cell {
    font-size: .83rem; color: var(--ops-text, #1D2939);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.dt-av {
    width: 24px; height: 24px; border-radius: 50%; flex: none;
    background: var(--ops-accent-soft, #ECFDF3); color: var(--ops-accent-dark, #039855);
    font-size: .62rem; font-weight: 700;
    display: inline-flex; align-items: center; justify-content: center;
}
.dt-name { display: inline-flex; align-items: center; gap: 8px; min-width: 0; }
.dt-tags { display: inline-flex; gap: 6px; overflow: hidden; }
.dt-tag {
    display: inline-flex; align-items: center; gap: 5px; padding: 2px 9px;
    border-radius: 999px; font-size: .72rem; font-weight: 600; white-space: nowrap;
}
.dt-star { color: var(--ops-border-strong, #D0D5DD); font-size: .9rem; }
.data-card [data-testid="stMarkdownContainer"] p { margin: 0 !important; }
.data-card .stCheckbox, .data-card .stCheckbox label { min-height: 0 !important; margin: 0 !important; }
.data-row [class*="st-key-open_"] button {
    min-height: 0 !important; height: auto !important; width: 100% !important;
    padding: 0 !important; border: none !important; background: transparent !important;
    box-shadow: none !important; justify-content: flex-start !important;
    text-align: left !important; font-weight: 500 !important; font-size: .83rem !important;
    color: var(--ops-text, #1D2939) !important;
}
.data-row [class*="st-key-open_"] button:hover { color: var(--ops-accent-dark, #039855) !important; }
.data-row [data-testid="stPopoverButton"] {
    min-height: 26px !important; height: 26px !important; width: 26px !important;
    padding: 0 !important; border: none !important; background: transparent !important;
    color: var(--ops-muted-fg, #667085) !important; box-shadow: none !important;
}
.data-row [data-testid="stPopoverButton"] [data-testid="stIconMaterial"] { display: none !important; }

/* ===== Barra de filtros genérica (Customer / KB) ===== */
.st-key-cust_rows {
    border: 1px solid var(--ops-border, #EAECF0); border-radius: 12px;
    background: var(--ops-surface, #fff); overflow: hidden; gap: 0 !important;
}
.st-key-cust_head { background: var(--ops-surface2, #F2F4F7);
    border-bottom: 1px solid var(--ops-border, #EAECF0); padding: 9px 14px !important; }
.st-key-cust_rows [class*="st-key-cust_row_"] {
    padding: 7px 14px !important;
    border-bottom: 1px solid var(--ops-border, #EAECF0);
    transition: background .12s ease;
}
.st-key-cust_rows [class*="st-key-cust_row_"]:last-child { border-bottom: none; }
.st-key-cust_rows [class*="st-key-cust_row_"]:hover { background: var(--ops-surface2, #F2F4F7); }
.st-key-cust_rows [data-testid="stHorizontalBlock"],
.st-key-cust_head [data-testid="stHorizontalBlock"] {
    gap: 0 !important; align-items: center !important;
}
.st-key-cust_rows [data-testid="stColumn"],
.st-key-cust_head [data-testid="stColumn"] { padding: 0 !important; min-width: 0 !important; }
.st-key-cust_rows [data-testid="stMarkdownContainer"] p,
.st-key-cust_head [data-testid="stMarkdownContainer"] p { margin: 0 !important; }
.st-key-cust_rows .stCheckbox, .st-key-cust_rows .stCheckbox label {
    min-height: 0 !important; margin: 0 !important;
}
.st-key-cust_rows [data-testid="stPopoverButton"] {
    min-height: 26px !important; height: 26px !important; width: 26px !important;
    padding: 0 !important; border: none !important; background: transparent !important;
    color: var(--ops-muted-fg, #667085) !important; box-shadow: none !important;
}
.st-key-cust_rows [data-testid="stPopoverButton"] [data-testid="stIconMaterial"] {
    display: none !important;
}

.st-key-cust_bar, .st-key-kb_bar {
    background: var(--ops-surface, #fff);
    border: 1px solid var(--ops-border, #EAECF0);
    border-radius: 10px; padding: 5px 12px; margin: 2px 0 12px;
    box-shadow: 0 1px 2px rgba(16, 24, 40, .04);
}
.st-key-cust_bar [data-testid="stHorizontalBlock"],
.st-key-kb_bar [data-testid="stHorizontalBlock"] {
    gap: 0 !important; align-items: center !important;
}
.st-key-cust_bar [data-testid="stColumn"],
.st-key-kb_bar [data-testid="stColumn"] { padding: 0 !important; min-width: 0 !important; }
.st-key-cust_bar [role="group"], .st-key-kb_bar [role="group"],
.st-key-cust_bar [data-testid="stTextInputRootElement"],
.st-key-kb_bar [data-testid="stTextInputRootElement"] {
    background: transparent !important; border: 1px solid transparent !important;
    box-shadow: none !important; border-radius: 8px !important;
    height: 34px !important; min-height: 34px !important;
}
.st-key-cust_bar [data-testid="stTextInputField"],
.st-key-kb_bar [data-testid="stTextInputField"] {
    height: 32px !important; min-height: 32px !important; font-size: .85rem !important;
}
.st-key-cust_bar [data-testid="stPopoverButton"],
.st-key-kb_bar [data-testid="stPopoverButton"] {
    min-height: 34px !important; height: 34px !important;
    border: 1px solid transparent !important; border-radius: 8px !important;
    background: transparent !important; box-shadow: none !important;
    color: var(--ops-muted-fg, #667085) !important;
    font-size: .85rem !important; font-weight: 600 !important; padding: 0 8px !important;
}
.st-key-cust_bar [data-testid="stPopoverButton"] p { font-size: .85rem !important; }

/* ===== Customer (referencia): estrella, organización y selección ===== */
.st-key-cust_rows [class*="st-key-cust_star_"] button,
.st-key-cust_rows [class*="st-key-cust_star_on_"] button {
    min-height: 24px !important; height: 24px !important; width: 24px !important;
    padding: 0 !important; border: none !important; background: transparent !important;
    box-shadow: none !important; color: var(--ops-border-strong, #D0D5DD) !important;
}
.st-key-cust_rows [class*="st-key-cust_star_"] button p,
.st-key-cust_rows [class*="st-key-cust_star_on_"] button p {
    font-size: 15px !important; line-height: 1 !important;
}
.st-key-cust_rows [class*="st-key-cust_star_on_"] button { color: var(--ops-yellow, #F79009) !important; }
/* Separación entre columnas: sin esto los números y sus cabeceras se pegan. */
.st-key-cust_rows .dt-cell, .st-key-cust_head .dt-th { padding-right: 16px; }
.st-key-cust_head .dt-th { overflow: hidden; text-overflow: ellipsis; }
.st-key-cust_rows .dt-cell:last-child { padding-right: 0; }
.dt-org { display: inline-flex; align-items: center; gap: 7px; min-width: 0; }
.dt-org-ico {
    width: 22px; height: 22px; border-radius: 6px; flex: none;
    display: inline-flex; align-items: center; justify-content: center;
    font-size: .68rem; font-weight: 700;
}
.cust-bulk {
    background: var(--ops-accent-soft, #ECFDF3); border: 1px solid var(--ops-border, #EAECF0);
    border-radius: 9px; padding: 5px 12px; font-size: .8rem;
    color: var(--ops-text, #1D2939); display: inline-block;
}
.cust-org-card {
    border: 1px solid var(--ops-border, #EAECF0); border-radius: 12px;
    background: var(--ops-surface, #fff); padding: 12px 14px; margin-bottom: 10px;
}
.cust-org-h {
    display: flex; align-items: center; gap: 9px; font-weight: 700; font-size: .9rem;
    color: var(--ops-text, #1D2939);
}
.cust-org-sub { font-size: .78rem; color: var(--ops-muted-fg, #667085); margin-top: 3px; }

/* ===== KPIs del detalle de cliente (referencia) ===== */
.cust-kpi {
    border: 1px solid var(--ops-border, #EAECF0); border-radius: 10px;
    background: var(--ops-surface, #fff); padding: 10px 14px; height: 100%;
}
.cust-kpi-l {
    font-size: .68rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase;
    color: var(--ops-muted-fg, #667085); white-space: nowrap;
}
.cust-kpi-v {
    font-size: 1.55rem; font-weight: 700; letter-spacing: -.02em;
    color: var(--ops-text, #1D2939); margin-top: 2px;
}
.cust-detail-h {
    display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
    font-size: 1.15rem; font-weight: 800; color: var(--ops-text, #1D2939);
}
.cust-chip {
    font-size: .72rem; font-weight: 600; padding: 2px 9px; border-radius: 999px;
    background: var(--ops-surface2, #F2F4F7); color: var(--ops-muted-fg, #667085);
}

/* ===== KPIs de la referencia (label, valor, delta, comparación) ===== */
.kpi2 {
    background: var(--ops-surface, #fff); border: 1px solid var(--ops-border, #EAECF0);
    border-radius: 12px; padding: 18px 20px; height: 100%;
}
.kpi2-label { font-size: .84rem; font-weight: 500; color: var(--ops-muted-fg, #667085); }
.kpi2-row { display: flex; align-items: baseline; gap: 10px; margin-top: 10px; }
.kpi2-value { font-size: 1.95rem; font-weight: 700; letter-spacing: -.02em; color: var(--ops-text, #1D2939); }
.kpi2-delta { font-size: .76rem; font-weight: 600; display: inline-flex; align-items: center; gap: 3px; }
.kpi2-delta.up { color: #05603A; }
.kpi2-delta.down { color: #B42318; }
.kpi2-delta.flat { color: #667085; }
.kpi2-sub { font-size: .76rem; color: var(--ops-muted-fg, #667085); margin-top: 6px; }

/* ---------- 7. Sidebar (navegación plana) ---------- */
section[data-testid="stSidebar"] .stButton button {
    justify-content: flex-start; text-align: left; border: none; background: transparent;
    min-height: 38px; padding: .3rem .75rem; font-weight: 600;
    color: var(--ops-text); border-radius: 10px;
}
section[data-testid="stSidebar"] .stButton button div { justify-content: flex-start; text-align: left; }
section[data-testid="stSidebar"] .stButton button:hover {
    background: var(--ops-surface2); border: none; color: var(--ops-text);
}
section[data-testid="stSidebar"] [class*="st-key-side_pin_"] button {
    font-weight: 500; font-size: .82rem; min-height: 32px;
}
section[data-testid="stSidebar"] [class*="st-key-side_unpin_"] button {
    min-height: 32px; color: var(--ops-muted-fg); justify-content: center;
}
.side-empty { font-size: .78rem; color: var(--ops-muted-fg); padding: 2px 8px 6px 8px; }
.nav-help {
    display: flex; align-items: center; gap: 10px; padding: 10px 12px; margin-top: 18px;
    border-top: 1px solid var(--ops-border); font-size: .88rem; font-weight: 600;
    color: var(--ops-muted-fg);
}

/* Static_CSS /*

"""

def notification_items(filter_type: str = "All") -> pd.DataFrame:
    """Compone la lista de notificaciones a partir de datos reales del sistema.

    Devuelve un DataFrame con una fila por evento notificable. Columnas:
      id         str  identificador único del evento (para marcar leído/no leído)
      tipo       str  'Tarea' | 'Excepción' | 'Nota' | 'Evento'
      autor      str  quién generó el evento (nombre o 'Sistema')
      accion     str  verbo + complemento en español
      sujeto     str  entidad afectada, se muestra en negrita en la línea 2
      snippet    str  texto corto de contexto (línea 3, truncada en CSS)
      ts         datetime  momento del evento (para agrupar por fecha y ordenar)
      link_to    str  página destino para goto()
      link_sel   dict kwargs para goto()
      tag        str  píldora opcional (estado, tipo de excepción, tipo de evento)
      is_sample  int  marca si el registro original era de ejemplo

    El parámetro filter_type filtra por tipo ('All' devuelve todos).

    

    """
    rows: list[dict] = []

    # --- Tareas: creación y completado ---------------------------------------
    tasks = q("SELECT id, title, task_type, mode, assignee, status, "
              "exception_id, shipment_id, created_at, completed_at, is_sample "
              "FROM tasks")
    for r in tasks.itertuples():
        autor_cre = r.assignee if r.assignee and r.assignee != UNASSIGNED else "Sistema"
        accion_cre = "asignó una tarea" if autor_cre != "Sistema" else "creó una tarea sin asignar"
        rows.append({
            "id": f"task_created_{r.id}",
            "tipo": "Tarea",
            "autor": autor_cre,
            "accion": accion_cre,
            "sujeto": f"Tarea {r.id}",
            "snippet": r.title,
            "ts": r.created_at,
            "link_to": "Tasks",
            "link_sel": {"sel_task": r.id, "task_view": "list"},
            "tag": L(r.status),
            "is_sample": r.is_sample,
        })
        if r.completed_at:
            rows.append({
                "id": f"task_done_{r.id}",
                "tipo": "Tarea",
                "autor": r.assignee or "Sistema",
                "accion": "completó la tarea",
                "sujeto": f"Tarea {r.id}",
                "snippet": r.title,
                "ts": r.completed_at,
                "link_to": "Tasks",
                "link_sel": {"sel_task": r.id, "task_view": "list"},
                "tag": "Hecha",
                "is_sample": r.is_sample,
            })

    # --- Excepciones: creación y resolución ----------------------------------
    exc = df_exceptions()
    for r in exc.itertuples():
        snippet = (r.description or "")[:180]
        rows.append({
            "id": f"exc_open_{r.id}",
            "tipo": "Excepción",
            "autor": r.assignee or "Sistema",
            "accion": "registró una excepción",
            "sujeto": f"Excepción {r.id}",
            "snippet": snippet,
            "ts": r.created_date + " 09:00",
            "link_to": "Exceptions",
            "link_sel": {"sel_exception": r.id, "exc_view": "detail"},
            "tag": L(r.exc_type),
            "is_sample": r.is_sample,
        })
        if r.resolved_at:
            rows.append({
                "id": f"exc_resolved_{r.id}",
                "tipo": "Excepción",
                "autor": r.assignee or "Sistema",
                "accion": "resolvió la excepción",
                "sujeto": f"Excepción {r.id}",
                "snippet": (r.resolution_notes or r.description or "")[:180],
                "ts": r.resolved_at,
                "link_to": "Exceptions",
                "link_sel": {"sel_exception": r.id, "exc_view": "detail"},
                "tag": "Resuelta",
                "is_sample": r.is_sample,
            })

    # --- Notas: equipo, envío, excepción, lote -------------------------------
    notes = q("SELECT id, entity_type, entity_id, author, body, created_at, is_sample "
              "FROM notes ORDER BY created_at DESC, id DESC LIMIT 60")
    for r in notes.itertuples():
        if r.entity_type == "shipment":
            label, to, sel = f"Envío {r.entity_id}", "Shipments", {
                "sel_shipment": r.entity_id, "ship_view": "detail"}
        elif r.entity_type == "exception":
            label, to, sel = f"Excepción {r.entity_id}", "Exceptions", {
                "sel_exception": r.entity_id, "exc_view": "detail"}
        elif r.entity_type == "batch":
            try:
                batch_id = int(r.entity_id)
            except (TypeError, ValueError):
                batch_id = None
            label, to, sel = f"Lote {r.entity_id}", "Batches & Products", {
                "sel_batch": batch_id, "bat_view": "lookup"}
        else:
            label, to, sel = "el equipo", "Resolution Hub", {}
        rows.append({
            "id": f"note_{r.id}",
            "tipo": "Nota",
            "autor": r.author or "Sistema",
            "accion": "dejó una nota en",
            "sujeto": label,
            "snippet": (r.body or "")[:180],
            "ts": r.created_at,
            "link_to": to,
            "link_sel": sel,
            "tag": "",
            "is_sample": r.is_sample,
        })

    # --- Eventos de envío ----------------------------------------------------
    ev = q("SELECT id, shipment_id, event_type, event_date, notes, created_by, is_sample "
           "FROM events ORDER BY event_date DESC, id DESC LIMIT 40")
    for r in ev.itertuples():
        rows.append({
            "id": f"event_{r.id}",
            "tipo": "Evento",
            "autor": r.created_by or "Sistema",
            "accion": f"registró «{L(r.event_type)}»",
            "sujeto": f"Envío {r.shipment_id}",
            "snippet": r.notes or "",
            "ts": r.event_date + " 12:00",
            "link_to": "Shipments",
            "link_sel": {"sel_shipment": r.shipment_id, "ship_view": "detail"},
            "tag": L(r.event_type),
            "is_sample": r.is_sample,
        })

    # --- Normalización -------------------------------------------------------
    if not rows:
        return pd.DataFrame(columns=[
            "id", "tipo", "autor", "accion", "sujeto", "snippet",
            "ts", "link_to", "link_sel", "tag", "is_sample",
        ])

    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["ts"], errors="coerce")
    df = df.dropna(subset=["ts"])
    df = df.sort_values("ts", ascending=False).reset_index(drop=True)

    if filter_type != "All":
        df = df[df["tipo"] == filter_type].reset_index(drop=True)

    return df

def _init_notif_state():
    st.session_state.setdefault("notif_read_ids", set())
    st.session_state.setdefault("notif_filter_open", False)
    st.session_state.setdefault("notif_filter_type", "All")

def render_notification_modal():
    """Popup de notificaciones con datos reales, filtros y navegación por clic."""
    from streamlit_js_eval import streamlit_js_eval
    
    # ---- Header con título ----
    st.markdown('<div class="notif-header-modal"><div class="notif-header-title">Notifications</div></div>', unsafe_allow_html=True)

    # ---- Filtros (Persona + Tipo) ----
    col_f1, col_f2 = st.columns(2)
    all_items = notification_items("All")
    if all_items.empty:
        st.info("No hay notificaciones todavía.")
        return
        
    autores = sorted(all_items["autor"].dropna().unique().tolist())
    tipos = ["All", "Tarea", "Excepción", "Nota", "Evento"]
    
    with col_f1:
        sel_autor = st.selectbox("Filtrar por persona", ["All"] + autores,
                                 format_func=lambda x: "Todos" if x == "All" else x,
                                 key="notif_filter_autor")
    with col_f2:
        sel_tipo = st.selectbox("Filtrar por tipo", tipos,
                                format_func=lambda x: "Todos" if x == "All" else x,
                                key="notif_filter_tipo")
    
    filtered = all_items.copy()
    if sel_autor != "All":
        filtered = filtered[filtered["autor"] == sel_autor]
    if sel_tipo != "All":
        filtered = filtered[filtered["tipo"] == sel_tipo]
        
    if filtered.empty:
        st.info("No hay notificaciones que coincidan con los filtros.")
        return

    # ---- Botón "Mark All as Read" ----
    if st.button("✓ Mark all as read", use_container_width=True, key="mark_all_notif"):
        st.session_state["last_seen_notif_ts"] = now().strftime("%Y-%m-%d %H:%M")
        st.rerun()

    # ---- Lista ----
    import json
    filtered["day"] = filtered["ts"].dt.date
    for day, group in filtered.groupby("day", sort=False):
        st.markdown(f'<div class="notif-date-separator">{_format_date_header(day)}</div>', unsafe_allow_html=True)
        
        for r in group.itertuples():
            last_seen = st.session_state.get("last_seen_notif_ts", "2000-01-01 00:00")
            is_unread = r.ts.strftime("%Y-%m-%d %H:%M") > last_seen
            
            color_map = {"Tarea": PURPLE, "Excepción": RED, "Nota": GREEN, "Evento": BLUE}
            bg = color_map.get(r.tipo, GRAY)
            initials = _avatar_initials(r.autor)
            dot = '<div class="notif-dot-unread"></div>' if is_unread else ""
            snippet_html = f'<div class="notif-item-snippet">{esc(r.snippet)}</div>' if r.snippet else ""
            
            # Empaquetamos la info de navegación
            link_to = r.link_to
            link_sel_json = json.dumps(r.link_sel)
            
            # HTML con onclick que guarda la navegación en el localStorage
            # y luego streamlit_js_eval lo lee
            card_html = f'''
            <div class="notif-item-btn" 
                 onclick="localStorage.setItem('notif_nav', JSON.stringify({{page: '{link_to}', sel: {link_sel_json}}})); window.location.reload();"
                 style="cursor:pointer;">
                <div class="notif-item-avatar" style="background:{bg}">{esc(initials)}</div>
                <div class="notif-item-body">
                    <div class="notif-item-text"><span class="who">{esc(r.autor)}</span> {esc(r.accion)} <span class="entity">{esc(r.sujeto)}</span></div>
                    {snippet_html}
                    <div class="notif-item-meta">{esc(_format_ts(r.ts))} · {esc(r.tipo)}</div>
                </div>{dot}
            </div>
            '''
            st.markdown(card_html, unsafe_allow_html=True)
            
    # ---- Al final, leemos el localStorage y navegamos si hay algo pendiente ----
    pending_nav = streamlit_js_eval(
        js_expressions="localStorage.getItem('notif_nav')",
        key="notif_nav_reader",
        want_output=True,
        hide_output=True,
    )
    
    if pending_nav:
        try:
            data = json.loads(pending_nav)
            page = data.get("page")
            sel = data.get("sel", {})
            
            # Limpiamos el localStorage para no repetir la navegación
            streamlit_js_eval(
                js_expressions="localStorage.removeItem('notif_nav')",
                key="notif_nav_cleaner",
                want_output=False,
                hide_output=True,
            )
            
            # Cerramos el modal y navegamos
            st.session_state["last_seen_notif_ts"] = now().strftime("%Y-%m-%d %H:%M")
            st.session_state["_show_notif_modal"] = False
            goto(page, **sel)
            st.rerun()
        except Exception:
            pass

def _mark_all_read(items: pd.DataFrame):
    """Marca como leídos todos los ítems visibles actualmente."""
    if items.empty:
        return
    st.session_state["notif_read_ids"] = set(st.session_state.get("notif_read_ids", set())) | set(items["id"])
    flash("Todas las notificaciones visibles marcadas como leídas.")
    st.rerun()


def _mark_one_read(item_id: str):
    st.session_state["notif_read_ids"] = set(st.session_state.get("notif_read_ids", set())) | {item_id}


def _format_ts(ts) -> str:
    """Timestamp relativo en español: 'Hoy 12:40', 'Ayer 09:00', '6 mar 2023'."""
    if pd.isna(ts):
        return "—"
    d = ts.date() if hasattr(ts, "date") else ts
    t = today()
    if d == t:
        return f"Hoy {ts:%H:%M}"
    if d == t - dt.timedelta(days=1):
        return f"Ayer {ts:%H:%M}"
    return f"{d.day} {MESES_ABR[d.month - 1]} {d.year}"


def _format_date_header(d) -> str:
    """Encabezado de grupo: '6 marzo 2023'."""
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def _avatar_initials(name: str) -> str:
    parts = [p for p in str(name).split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


def notification_panel():
    """Panel de notificaciones estilo modal flotante. Reutiliza datos reales del sistema."""
    _init_notif_state()

    # ---- Header (título + acciones ⤢ / ✕) --------------------------------
    head_l, head_r = st.columns([4, 1.4], vertical_alignment="center")
    with head_l:
        st.markdown('<div class="notif-title">Notifications</div>', unsafe_allow_html=True)
    with head_r:
        b_expand, b_close = st.columns(2)
        if b_expand.button("⤢", key="notif_expand", help="Abrir en página completa"):
            target_map = {"Tarea": "Tasks", "Excepción": "Exceptions",
                          "Nota": "Resolution Hub", "Evento": "Shipments", "All": "Tasks"}
            target = target_map.get(st.session_state.get("notif_filter_type", "All"), "Tasks")
            st.session_state["_set_nav"] = target
            st.session_state["_notif_close"] = True
            st.rerun()
        if b_close.button("✕", key="notif_close_btn", help="Cerrar panel"):
            st.session_state["_notif_close"] = True
            st.rerun()

    # ---- Toolbar: Filters | Mark all as read -----------------------------
    tb_l, tb_r = st.columns([1.4, 2.2], vertical_alignment="center")
    with tb_l:
        if tb_l.button("🔽 Filters", key="notif_filters_btn"):
            st.session_state["notif_filter_open"] = not st.session_state.get("notif_filter_open", False)
    with tb_r:
        if tb_r.button("✓ Mark all as read", key="notif_mark_all"):
            _mark_all_read(notification_items(st.session_state.get("notif_filter_type", "All")))

    if st.session_state.get("notif_filter_open"):
        st.selectbox(
            "Tipo de notificación",
            ["All", "Tarea", "Excepción", "Nota", "Evento"],
            format_func=lambda x: "Todas" if x == "All" else x,
            key="notif_filter_type",
        )

    # ---- Lista ----------------------------------------------------------
    items = notification_items(st.session_state.get("notif_filter_type", "All"))
    if items.empty:
        st.markdown('<div class="notif-empty">No hay notificaciones para mostrar.</div>',
                    unsafe_allow_html=True)
        return

    read_ids = set(st.session_state.get("notif_read_ids", set()))
    items = items.copy()
    items["is_unread"] = ~items["id"].isin(read_ids)
    items["day"] = items["ts"].dt.date

    html_rows: list[str] = ['<div class="notif-list">']
    for day, group in items.groupby("day", sort=True):
        html_rows.append(f'<div class="notif-date">{esc(_format_date_header(day))}</div>')
        for r in group.itertuples():
            unread = "unread" if r.is_unread else ""
            tag_html = f'<span class="notif-tag">{esc(r.tag)}</span>' if r.tag else ""
            dot_html = '<div class="notif-dot"></div>' if r.is_unread else '<div></div>'
            html_rows.append(
                f'<div class="notif-row {unread}" data-id="{esc(r.id)}">'
                f'<div class="notif-accent"></div>'
                f'<div class="notif-avatar">{esc(_avatar_initials(r.autor))}</div>'
                f'<div class="notif-content">'
                f'<div class="notif-line1"><span class="who">{esc(r.autor)}</span> {esc(r.accion)}</div>'
                f'<div class="notif-line2">{esc(r.sujeto)} {tag_html}</div>'
                f'<div class="notif-line3">{esc(r.snippet)}</div>'
                f'<div class="notif-line4"><span>{esc(_format_ts(r.ts))}</span>'
                f'<span>·</span><span>{esc(r.tipo)}</span></div>'
                f'</div>{dot_html}</div>'
            )
    html_rows.append('</div><div class="notif-fade"></div>')
    st.markdown("".join(html_rows), unsafe_allow_html=True)

    st.markdown('<div class="muted" style="margin-top:8px">Acciones rápidas</div>',
                unsafe_allow_html=True)
    for r in items.itertuples():
        c1, c2, c3 = st.columns([6, 1.4, 1.2], vertical_alignment="center")
        c1.markdown(f'<span class="muted" style="font-size:.8rem">'
                    f'<b>{esc(r.sujeto)}</b> · {esc(r.autor)} · {esc(_format_ts(r.ts))}</span>',
                    unsafe_allow_html=True)
        if c2.button("Abrir", key=f"notif_open_{r.id}",
                     on_click=lambda sel=r.link_sel, to=r.link_to: goto(to, **sel) or None):
            _mark_one_read(r.id)
        if r.is_unread and c3.button("Marcar leída", key=f"notif_read_{r.id}"):
            _mark_one_read(r.id)
            st.rerun()

def _mark_all_read(items: pd.DataFrame):
    """Marca como leídos todos los ítems visibles actualmente."""
    if items.empty:
        return
    st.session_state["notif_read_ids"] = set(st.session_state.get("notif_read_ids", set())) | set(items["id"])
    flash("Todas las notificaciones visibles marcadas como leídas.")
    st.rerun()


def _mark_one_read(item_id: str):
    st.session_state["notif_read_ids"] = set(st.session_state.get("notif_read_ids", set())) | {item_id}


def _format_ts(ts) -> str:
    """Timestamp relativo en español: 'Hoy 12:40', 'Ayer 09:00', '6 mar 2023'."""
    if pd.isna(ts):
        return "—"
    d = ts.date() if hasattr(ts, "date") else ts
    t = today()
    if d == t:
        return f"Hoy {ts:%H:%M}"
    if d == t - dt.timedelta(days=1):
        return f"Ayer {ts:%H:%M}"
    return f"{d.day} {MESES_ABR[d.month - 1]} {d.year}"


def _format_date_header(d) -> str:
    """Encabezado de grupo: '6 marzo 2023'."""
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def _avatar_initials(name: str) -> str:
    parts = [p for p in str(name).split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


def notification_panel():
    """Panel de notificaciones estilo modal flotante. Reutiliza datos reales del sistema."""
    _init_notif_state()

    # ---- Header (título + acciones ⤢ / ✕) --------------------------------
    head_l, head_r = st.columns([4, 1.4], vertical_alignment="center")
    with head_l:
        st.markdown('<div class="notif-title">Notifications</div>', unsafe_allow_html=True)
    with head_r:
        b_expand, b_close = st.columns(2)
        if b_expand.button("⤢", key="notif_expand", help="Abrir en página completa"):
            # Navega a la sección dominante según el filtro activo
            target_map = {"Tarea": "Tasks", "Excepción": "Exceptions",
                          "Nota": "Resolution Hub", "Evento": "Shipments", "All": "Tasks"}
            target = target_map.get(st.session_state.get("notif_filter_type", "All"), "Tasks")
            st.session_state["_set_nav"] = target
            st.session_state["_notif_close"] = True
            st.rerun()
        if b_close.button("✕", key="notif_close_btn", help="Cerrar panel"):
            st.session_state["_notif_close"] = True
            st.rerun()

    # ---- Toolbar: Filters | Mark all as read -----------------------------
    tb_l, tb_r = st.columns([1.4, 2.2], vertical_alignment="center")
    with tb_l:
        if tb_l.button("🔽 Filters", key="notif_filters_btn"):
            st.session_state["notif_filter_open"] = not st.session_state.get("notif_filter_open", False)
    with tb_r:
        if tb_r.button("✓ Mark all as read", key="notif_mark_all"):
            _mark_all_read(notification_items(st.session_state.get("notif_filter_type", "All")))

    if st.session_state.get("notif_filter_open"):
        st.selectbox(
            "Tipo de notificación",
            ["All", "Tarea", "Excepción", "Nota", "Evento"],
            format_func=lambda x: "Todas" if x == "All" else x,
            key="notif_filter_type",
        )

    # ---- Lista ----------------------------------------------------------
    items = notification_items(st.session_state.get("notif_filter_type", "All"))
    if items.empty:
        st.markdown('<div class="notif-empty">No hay notificaciones para mostrar.</div>',
                    unsafe_allow_html=True)
        return

    read_ids = set(st.session_state.get("notif_read_ids", set()))
    items = items.copy()
    items["is_unread"] = ~items["id"].isin(read_ids)
    items["day"] = items["ts"].dt.date

    # Render agrupado por fecha
    html_rows: list[str] = ['<div class="notif-list">']
    for day, group in items.groupby("day", sort=True):
        html_rows.append(f'<div class="notif-date">{esc(_format_date_header(day))}</div>')
        for r in group.itertuples():
            unread = "unread" if r.is_unread else ""
            tag_html = f'<span class="notif-tag">{esc(r.tag)}</span>' if r.tag else ""
            dot_html = '<div class="notif-dot"></div>' if r.is_unread else '<div></div>'
            html_rows.append(
                f'<div class="notif-row {unread}" data-id="{esc(r.id)}">'
                f'<div class="notif-accent"></div>'
                f'<div class="notif-avatar">{esc(_avatar_initials(r.autor))}</div>'
                f'<div class="notif-content">'
                f'<div class="notif-line1"><span class="who">{esc(r.autor)}</span> {esc(r.accion)}</div>'
                f'<div class="notif-line2">{esc(r.sujeto)} {tag_html}</div>'
                f'<div class="notif-line3">{esc(r.snippet)}</div>'
                f'<div class="notif-line4"><span>{esc(_format_ts(r.ts))}</span>'
                f'<span>·</span><span>{esc(r.tipo)}</span></div>'
                f'</div>{dot_html}</div>'
            )
    html_rows.append('</div><div class="notif-fade"></div>')
    st.markdown("".join(html_rows), unsafe_allow_html=True)

    # ---- Acciones por ítem (un solo botón "Abrir" en columna debajo,
    #       para no romper el HTML con widgets dentro de las filas) --------
    st.markdown('<div class="muted" style="margin-top:8px">Acciones rápidas</div>',
                unsafe_allow_html=True)
    for r in items.itertuples():
        c1, c2, c3 = st.columns([6, 1.4, 1.2], vertical_alignment="center")
        c1.markdown(f'<span class="muted" style="font-size:.8rem">'
                    f'<b>{esc(r.sujeto)}</b> · {esc(r.autor)} · {esc(_format_ts(r.ts))}</span>',
                    unsafe_allow_html=True)
        if c2.button("Abrir", key=f"notif_open_{r.id}",
                     on_click=lambda sel=r.link_sel, to=r.link_to: goto(to, **sel) or None):
            _mark_one_read(r.id)
        if r.is_unread and c3.button("Marcar leída", key=f"notif_read_{r.id}"):
            _mark_one_read(r.id)
            st.rerun()


def theme_type():
    """Tema activo: primero el del cliente (permite alternarlo en el menú).

    Si el cliente no lo expone, se usa el tema fijado en .streamlit/config.toml
    (theme.base) antes de caer a la preferencia del sistema operativo.
    """
    forced = st.session_state.get("theme_mode")
    if forced in ("light", "dark"):
        return forced
    try:
        base = st.get_option("theme.base")
        if base in ("light", "dark"):
            return base
    except Exception:
        pass
    try:
        t = st.context.theme.type
        return t if t in ("light", "dark") else None
    except Exception:
        return None


def css_vars(p: dict) -> str:
    return ";".join(f"--ops-{k}:{v}" for k, v in p.items())

TICKET_WORKSPACE_CSS = """
/* ===== Ticket Workspace (tw-*) — namespaced, no afecta otras secciones ===== */
.tw-shell { background: var(--ops-bg); border-radius: 14px; padding: 0; }
.tw-header { display:flex; align-items:center; gap:12px; padding:14px 20px; border-bottom:1px solid var(--ops-border);
  background: var(--ops-surface); border-radius:14px 14px 0 0; }
.tw-back { background:transparent; border:none; color:var(--ops-muted-fg); font-size:1.1rem; cursor:pointer; padding:4px 8px; border-radius:8px; }
.tw-back:hover { background: var(--ops-surface2); }
.tw-id { font-weight:800; color:var(--ops-text); font-size:1rem; }
.tw-subject { color:var(--ops-text); font-size:1rem; font-weight:500; }
.tw-star { color: var(--ops-yellow); margin-left:4px; }
.tw-spacer { flex:1; }
.tw-icon-btn { width:34px; height:34px; border-radius:8px; border:1px solid var(--ops-border); background:var(--ops-surface);
  color:var(--ops-muted-fg); cursor:pointer; display:inline-flex; align-items:center; justify-content:center; }
.tw-icon-btn:hover { background: var(--ops-surface2); }
.tw-primary { background: var(--ops-accent); color:#fff; border:1px solid var(--ops-accent); border-radius:8px;
  padding:8px 14px; font-weight:600; font-size:.85rem; cursor:pointer; }
.tw-primary:hover { background: var(--ops-accent-dark); border-color: var(--ops-accent-dark); }
.tw-caret { background: var(--ops-accent); color:#fff; border:1px solid var(--ops-accent); border-radius:0 8px 8px 0;
  padding:8px 10px; cursor:pointer; }
.tw-tabs { display:flex; gap:28px; padding:0 24px; border-bottom:1px solid var(--ops-border); background: var(--ops-surface); }
.tw-tab { padding:12px 0; font-size:.88rem; font-weight:600; color: var(--ops-muted-fg); cursor:pointer;
  border-bottom:2px solid transparent; margin-bottom:-1px; }
.tw-tab:hover { color: var(--ops-text); }
.tw-tab.active { color: var(--ops-text); border-bottom-color: var(--ops-accent); }
.tw-body { display:grid; grid-template-columns: 1fr 320px; min-height: 560px; background: var(--ops-surface); border-radius:0 0 14px 14px; }
.tw-chat-col { display:flex; flex-direction:column; border-right:1px solid var(--ops-border); min-width:0; }
.tw-chat-scroll { flex:1; overflow-y:auto; padding:20px 24px; display:flex; flex-direction:column; gap:14px; }
.tw-sys { display:flex; align-items:center; gap:10px; padding:8px 0; font-size:.78rem; color:var(--ops-muted-fg); }
.tw-sys-badge { width:22px; height:22px; border-radius:50%; background:var(--ops-surface2); display:inline-flex;
  align-items:center; justify-content:center; font-size:.7rem; flex:none; }
.tw-msg { display:flex; gap:10px; align-items:flex-start; }
.tw-msg-avatar { width:34px; height:34px; border-radius:50%; background: var(--ops-accent); color:#fff; font-weight:700;
  font-size:.75rem; display:flex; align-items:center; justify-content:center; flex:none; }
.tw-msg-body { flex:1; min-width:0; }
.tw-msg-meta { font-size:.74rem; color:var(--ops-muted-fg); margin-bottom:3px; }
.tw-msg-meta b { color:var(--ops-text); }
.tw-msg-text { font-size:.9rem; color:var(--ops-text); line-height:1.45; }
.tw-editor { border-top:1px solid var(--ops-border); padding:14px 20px; background:var(--ops-surface); }
.tw-editor-top { display:flex; gap:8px; margin-bottom:8px; }
.tw-chip { background: var(--ops-surface2); border:1px solid var(--ops-border); padding:3px 9px; border-radius:6px;
  font-size:.74rem; color:var(--ops-text); font-weight:600; }
.tw-editor-input { border:1px solid var(--ops-border); border-radius:8px; padding:10px 12px; min-height:64px;
  font-size:.88rem; color:var(--ops-muted-fg); background:var(--ops-surface); }
.tw-editor-bottom { display:flex; justify-content:space-between; align-items:center; margin-top:8px; }
.tw-editor-tools { display:flex; gap:10px; color:var(--ops-muted-fg); font-size:.9rem; }
.tw-btn-ghost { background:transparent; border:none; color:var(--ops-text); font-weight:600; font-size:.82rem; cursor:pointer;
  padding:6px 10px; border-radius:6px; }
.tw-btn-ghost:hover { background: var(--ops-surface2); }
.tw-btn-dark { background:#1D2939; color:#fff; border:none; border-radius:8px; padding:8px 16px;
  font-weight:600; font-size:.82rem; cursor:pointer; }
.tw-btn-dark:hover { background:#101828; }
/* Panel derecho */
.tw-right { padding:20px; overflow-y:auto; background:var(--ops-surface); display:flex; flex-direction:column; gap:20px; }
.tw-sec { display:flex; flex-direction:column; gap:8px; }
.tw-sec-h { display:flex; justify-content:space-between; align-items:center; }
.tw-sec-t { font-size:.82rem; font-weight:700; color:var(--ops-text); }
.tw-sec-action { font-size:.75rem; color:var(--ops-muted-fg); cursor:pointer; }
.tw-card { border:1px solid var(--ops-border); border-radius:8px; padding:8px 10px; background:var(--ops-surface);
  display:flex; align-items:center; justify-content:space-between; gap:8px; font-size:.82rem; color:var(--ops-text); }
.tw-avatar-sm { width:22px; height:22px; border-radius:50%; background:var(--ops-indigo); color:#fff;
  font-size:.65rem; font-weight:700; display:inline-flex; align-items:center; justify-content:center; flex:none; }
.tw-transfer-input { display:flex; align-items:center; gap:6px; border:1px solid var(--ops-border); border-radius:6px;
  padding:6px 10px; font-size:.8rem; color:var(--ops-muted-fg); background:var(--ops-surface); }
.tw-link-green { color: var(--ops-accent-dark); font-weight:600; font-size:.78rem; cursor:pointer; }
.tw-integration { border:1px solid var(--ops-border); border-radius:8px; padding:12px; background:var(--ops-surface); }
.tw-integration-head { display:flex; gap:6px; align-items:center; font-weight:700; font-size:.85rem; color:var(--ops-text); margin-bottom:8px; }
.tw-integration-row { display:flex; justify-content:space-between; font-size:.78rem; color:var(--ops-text); padding:2px 0; }
.tw-integration-row span:first-child { color: var(--ops-muted-fg); }
.tw-stepper { display:flex; align-items:center; justify-content:space-between; margin:10px 0 6px; position:relative; }
.tw-stepper::before { content:""; position:absolute; top:6px; left:6px; right:6px; height:2px; background: var(--ops-border); z-index:1; }
.tw-step { position:relative; z-index:2; display:flex; flex-direction:column; align-items:center; gap:4px;
  font-size:.65rem; color:var(--ops-muted-fg); background: var(--ops-surface); padding:0 4px; }
.tw-step-dot { width:10px; height:10px; border-radius:50%; background: var(--ops-border); }
.tw-step.done .tw-step-dot { background: var(--ops-green); }
.tw-step.done { color: var(--ops-text); font-weight:600; }
.tw-detail-row { display:flex; justify-content:space-between; font-size:.78rem; padding:4px 0; color:var(--ops-text); }
.tw-detail-row span:first-child { color: var(--ops-muted-fg); }
.tw-tag { display:inline-flex; align-items:center; gap:4px; background: var(--ops-surface2); border:1px solid var(--ops-border);
  border-radius:6px; padding:2px 8px; font-size:.72rem; font-weight:600; color:var(--ops-text); margin:2px 4px 2px 0; }
.tw-empty { color: var(--ops-muted-fg); font-size:.8rem; padding:8px 0; }
@media (max-width: 1100px) {
  .tw-body { grid-template-columns: 1fr; }
  .tw-chat-col { border-right:none; border-bottom:1px solid var(--ops-border); }
}
"""


DARK_UI = '''
.stApp, body { background: var(--ops-bg) !important; color: var(--ops-text) !important; }
[data-testid="stHeader"] { background: transparent !important; }
[data-testid="stSidebar"] { background: var(--ops-surface) !important; }
[role="group"], [data-testid="stTextInputRootElement"] {
    background: var(--ops-surface2) !important; color: var(--ops-text) !important; }
[role="group"] input, [data-testid="stTextInputField"] {
    color: var(--ops-text) !important; }
textarea { background: var(--ops-surface2) !important; color: var(--ops-text) !important; }
.stButton button:not([kind="primary"]) {
    background: var(--ops-surface) !important; color: var(--ops-text) !important; }
div[data-testid="stExpander"] { background: var(--ops-surface) !important;
    border: 1px solid var(--ops-border) !important; }
div[data-testid="stExpander"] summary {
    background: var(--ops-surface2) !important; color: var(--ops-text) !important; }
div[data-testid="stExpander"] summary p { color: var(--ops-text) !important; }
[data-testid="stPopoverButton"] {
    background: var(--ops-surface2) !important; color: var(--ops-text) !important;
    border: 1px solid var(--ops-border) !important; }
[data-testid="stPopoverButton"] p { color: var(--ops-text) !important; }
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {
    color: #fff !important; }
[data-testid="stMetricValue"], [data-testid="stMarkdownContainer"] h1,
[data-testid="stMarkdownContainer"] h2, [data-testid="stMarkdownContainer"] h3 {
    color: var(--ops-text) !important; }
'''


def build_css() -> str:
    tt = theme_type()
    if tt == "dark":
        base = f":root{{{css_vars(DARK)}}}"
    elif tt == "light":
        base = f":root{{{css_vars(LIGHT)}}}"
    else:
        base = f":root{{{css_vars(LIGHT)}}}@media (prefers-color-scheme: dark){{:root{{{css_vars(DARK)}}}}}"
    extra = DARK_UI if tt == "dark" else ""
    return ("<style>" + base + STATIC_CSS + TICKET_WORKSPACE_CSS + TICKET_LIST_CSS
            + extra + "</style>")


# ---------------------------------------------------------------------------
# Utilidades pequeñas (sin cambios de comportamiento)
# ---------------------------------------------------------------------------
def today() -> dt.date:
    return dt.date.today()


def now() -> dt.datetime:
    return dt.datetime.now().replace(second=0, microsecond=0)


def parse_date(s):
    return dt.date.fromisoformat(s[:10]) if s else None


def parse_dt(s) -> dt.datetime:
    return dt.datetime.strptime(s, "%Y-%m-%d %H:%M")


def L(x) -> str:
    return ES.get(x, x)


def fdate(s) -> str:
    if s is None or (not isinstance(s, str) and pd.isna(s)):
        return "-"
    if isinstance(s, pd.Timestamp):
        s = s.date()
    d = parse_date(s) if isinstance(s, str) else s
    return f"{d.day:02d} {MESES_ABR[d.month - 1]} {d.year}" if d else "-"


def fdate_long(d: dt.date) -> str:
    return f"{DIAS_LARGO[d.weekday()]} {d.day} de {MESES[d.month - 1]} de {d.year}"


def fnum(x) -> str:
    return f"{x:,.0f}".replace(",", ".")


def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def pill_color(text: str) -> tuple[str, str]:
    return PILL.get(text, ("#EAECF0", "#344054"))


def badge(text, color=None) -> str:
    """Badge tipo píldora. Si se pasa un color de fondo, se calcula texto blanco."""
    if color:
        return (f'<span class="badge" style="background:{color};color:#fff;border-color:{color}">'
                f'{esc(text)}</span>')
    bg, fg = pill_color(text)
    return f'<span class="badge" style="background:{bg};color:{fg}">{esc(text)}</span>'


def status_badge(text) -> str:
    """Badge de estado con punto de color y fondo pastel."""
    bg, fg = pill_color(text)
    return (f'<span class="badge" style="background:{bg};color:{fg}">'
            f'<span class="badge-dot" style="background:{fg}"></span>{esc(text)}</span>')


def src_badge(is_sample) -> str:
    return badge("EJEMPLO") if is_sample else ""


def show_df(df: pd.DataFrame, **kw):
    try:
        st.dataframe(df, width="stretch", hide_index=True, **kw)
    except Exception:
        st.dataframe(df, use_container_width=True, hide_index=True, **kw)


def show_chart(chart):
    try:
        if theme_type() == "dark":
            chart = chart.configure(
                background="transparent",
                axis=alt.AxisConfig(labelColor="#9BA7B4", titleColor="#9BA7B4",
                                    gridColor="#2A313C", domainColor="#2A313C"),
                legend=alt.LegendConfig(labelColor="#9BA7B4", titleColor="#9BA7B4"),
                view=alt.ViewConfig(stroke=None))
    except Exception:
        pass
    try:
        st.altair_chart(chart, width="stretch", theme=None)
    except Exception:
        st.altair_chart(chart, use_container_width=True)


def fk(form: str, field: str = "f") -> str:
    return f"{form}__{field}__{st.session_state.get('ver_' + form, 0)}"


def bump(form: str):
    st.session_state["ver_" + form] = st.session_state.get("ver_" + form, 0) + 1


def flash(msg: str, kind: str = "success"):
    st.session_state.setdefault("_flash", []).append((kind, msg))


def show_flash():
    for kind, msg in st.session_state.pop("_flash", []):
        if kind == "error":
            st.error(msg, icon="⚠️")
        else:
            st.toast(msg, icon="✅" if kind == "success" else "ℹ️")


def goto(page: str, **selection):
    st.session_state["_set_nav"] = page
    for k, v in selection.items():
        st.session_state["_set_" + k] = v


def pick(key, options, label, fmt=str):
    if not options:
        return None
    if st.session_state.get(key) not in options:
        st.session_state[key] = options[0]
    return st.selectbox(label, options, key=key, format_func=fmt)


def view_switch(key: str, options: dict) -> str:
    keys = list(options)
    if st.session_state.get(key) not in keys:
        st.session_state[key] = keys[0]
    try:
        st.segmented_control("Vista", keys, format_func=options.get, key=key, label_visibility="collapsed")
    except Exception:
        st.radio("Vista", keys, format_func=options.get, key=key, horizontal=True, label_visibility="collapsed")
    return st.session_state.get(key) or keys[0]


KEEP_KEYS = ["hub_search", "hub_shipment", "sel_shipment", "sel_exception", "sel_batch", "sel_task", "ship_view",
             "bat_view", "exc_view", "task_view", "ship_filter_text", "ship_filter_status", "ship_adv_cols",
             "batch_filter", "exc_f_status", "exc_f_who", "exc_f_type", "exc_f_risk", "tf_type", "tf_mode",
             "tf_status", "tf_who", "tf_due", "tf_sort", "tf_order", "tf_range", "cal_who", "an_ship",
             "nav_section", "nav_page"]


def keep_state():
    for k in KEEP_KEYS:
        if k in st.session_state:
            st.session_state[k] = st.session_state[k]


class Slots:
    def __init__(self):
        self.slots, self.summary = {}, None

    def at(self, name):
        self.slots[name] = st.empty()

    def end(self):
        self.summary = st.empty()

    def show(self, errors) -> bool:
        if not errors:
            return False
        by_field, loose = {}, []
        for f, m in errors:
            by_field.setdefault(f, []).append(m)
        for f, msgs in by_field.items():
            if f in self.slots:
                self.slots[f].error(" ".join(msgs), icon="⚠️")
            else:
                loose += msgs
        text = f"No se pudo guardar. Revisa los {len(by_field)} campo(s) marcado(s)."
        if loose:
            text += "\n\n" + "\n\n".join(loose)
        (self.summary or st).error(text, icon="⚠️")
        return True


def field(fs: Slots, name: str, container, kind: str, *args, **kw):
    with (container if container is not None else nullcontext()):
        value = getattr(st, kind)(*args, **kw)
        fs.at(name)
    return value


def empty_state(title: str, hint: str, action=None):
    with st.container(border=True):
        st.markdown(f"**{esc(title)}**")
        st.markdown(f'<div class="muted">{esc(hint)}</div>', unsafe_allow_html=True)
        if action:
            key, label, cb, args, kwargs = action
            st.button(label, key=key, on_click=cb, args=args, kwargs=kwargs or {})


def saving():
    return st.spinner("Guardando cambios...")


# ---------------------------------------------------------------------------
# Capa de base de datos (sin cambios)
# ---------------------------------------------------------------------------
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


@contextmanager
def tx():
    c = conn()
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()


def q(sql: str, params=()) -> pd.DataFrame:
    c = conn()
    try:
        df = pd.read_sql_query(sql, c, params=params)
    finally:
        c.close()
    for col in df.columns:
        if not pd.api.types.is_numeric_dtype(df[col]):
            s = df[col].astype(object)
            df[col] = s.where(s.notna(), None)
    return df


def one(sql: str, params=()):
    c = conn()
    try:
        r = c.execute(sql, params).fetchone()
        return dict(r) if r else None
    finally:
        c.close()


def run(sql: str, params=()):
    with tx() as c:
        return c.execute(sql, params).lastrowid


def get_setting(key: str) -> str:
    r = one("SELECT value FROM settings WHERE key=?", (key,))
    return r["value"] if r else DEFAULT_SETTINGS[key]


def set_setting(key: str, value):
    run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)))


def team() -> list[str]:
    return [m.strip() for m in get_setting("team_members").split(",") if m.strip()]


def assignee_options(current=None) -> list[str]:
    opts = [UNASSIGNED] + team()
    if current and current not in opts:
        opts.append(current)
    return opts


# ---------------------------------------------------------------------------
# Contactos: canal preferido y consentimiento de WhatsApp.
# La tabla no guarda credenciales ni tokens; el envío real sigue sin integrarse.
# ---------------------------------------------------------------------------
def contacts(role: str | None = None) -> list[dict]:
    """Contactos registrados (equipo primero). Lista vacía si aún no hay ninguno."""
    sql = "SELECT * FROM contacts"
    params: tuple = ()
    if role:
        sql += " WHERE role=?"
        params = (role,)
    sql += " ORDER BY CASE role WHEN 'team' THEN 0 ELSE 1 END, name COLLATE NOCASE"
    return q(sql, params).to_dict("records")


def contact_for(name: str) -> dict | None:
    if not (name or "").strip():
        return None
    return one("SELECT * FROM contacts WHERE name=?", (name.strip(),))


def contact_wa_ok(c) -> bool:
    """Solo con consentimiento explícito se puede escribir por WhatsApp."""
    return bool(c) and int(c.get("whatsapp_enabled") or 0) == 1


def contact_channels(c) -> list[str]:
    """Canales seleccionables: WhatsApp solo con consentimiento; TrazaData siempre."""
    return ["WhatsApp", "TrazaData"] if contact_wa_ok(c) else ["TrazaData"]


def contact_default_channel(c) -> str:
    """Canal por defecto = canal preferido; sin consentimiento siempre TrazaData."""
    if not contact_wa_ok(c):
        return "TrazaData"
    pref = str(c.get("preferred_channel") or "trazadata").lower()
    return "WhatsApp" if pref in ("whatsapp", "ambos") else "TrazaData"


def contact_channel_label(c) -> str:
    """Texto corto del canal disponible para mostrarlo en el selector «Para»."""
    if contact_wa_ok(c):
        return "WhatsApp autorizado"
    return "solo TrazaData"


def contact_channels_of(c) -> list[str]:
    """Todos los canales por los que la persona acepta comunicación."""
    canales = ["TrazaData"]           # interno: siempre disponible
    if contact_wa_ok(c):
        canales.append("WhatsApp")
    return canales


def contact_channels_label(c) -> str:
    """«TrazaData · WhatsApp (preferido)»: resumen de canales autorizados."""
    canales = contact_channels_of(c)
    txt = " · ".join(canales)
    pref = str(c.get("preferred_channel") or "").lower()
    if len(canales) > 1:
        pref_lbl = CHANNEL_ES.get(pref, "")
        if pref_lbl and pref_lbl in canales:
            txt += f"  (preferido: {pref_lbl})"
    return txt


def contact_options(prefer: str | None = None) -> list[dict]:
    """Contactos para el selector «Para», con el cliente del envío al principio."""
    rows = contacts()
    names = {r["name"] for r in rows}
    p = (prefer or "").strip()
    if p and p not in names:
        # Cliente recién creado: aparece sin consentimiento y sin teléfono inventado.
        rows.insert(0, {"id": None, "name": p, "role": "client", "phone": "",
                        "phone_verified": 0, "whatsapp_enabled": 0,
                        "preferred_channel": "trazadata", "consent_at": "",
                        "consent_source": "", "created_at": ""})
    elif p:
        rows.sort(key=lambda r: 0 if r["name"] == p else 1)
    return rows


def ensure_contacts_seed() -> int:
    """Siembra contactos con el equipo y los clientes de shipments (idempotente).

    No inventa teléfonos: phone queda vacío y whatsapp_enabled = 0.
    """
    t = now().strftime("%Y-%m-%d %H:%M")
    nuevos = 0
    with tx() as c:
        for n in team():
            nuevos += c.execute("INSERT OR IGNORE INTO contacts(name,role,created_at) "
                                "VALUES(?,?,?)", (n, "team", t)).rowcount
        for (cust,) in c.execute("SELECT DISTINCT customer FROM shipments "
                                 "WHERE TRIM(COALESCE(customer,'')) <> '' ORDER BY customer"):
            nuevos += c.execute("INSERT OR IGNORE INTO contacts(name,role,created_at) "
                                "VALUES(?,?,?)", (cust.strip(), "client", t)).rowcount
    return nuevos


def save_contact(name: str, phone: str, whatsapp: bool, preferred: str, verified: bool):
    run("UPDATE contacts SET phone=?,whatsapp_enabled=?,preferred_channel=?,phone_verified=? "
        "WHERE name=?",
        ((phone or "").strip(), int(bool(whatsapp)), preferred, int(bool(verified)), name))


def set_contact_consent(name: str, source: str = "manual"):
    run("UPDATE contacts SET consent_at=?, consent_source=? WHERE name=?",
        (now().strftime("%Y-%m-%d %H:%M"), source, name))


def upsert_contact_profile(name: str, email: str = "", phone: str = "", organization: str = "",
                           role: str = "client") -> None:
    """Crea o actualiza el perfil del contacto. El nombre es la clave y no se renombra."""
    name = (name or "").strip()
    if not name:
        return
    email, phone, organization = (email or "").strip(), (phone or "").strip(), (organization or "").strip()
    if contact_for(name):
        run("UPDATE contacts SET email=?, phone=?, organization=?, role=? WHERE name=?",
            (email, phone, organization, role, name))
    else:
        run("INSERT INTO contacts(name,role,email,phone,organization,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (name, role, email, phone, organization, now().strftime("%Y-%m-%d %H:%M")))


def create_contact(name: str, role: str = "client", email: str = "", phone: str = "",
                   organization: str = "") -> str:
    """Alta de cliente. Devuelve '' si se creó o el mensaje de error para mostrar."""
    name = (name or "").strip()
    if not name:
        return "El nombre es obligatorio."
    if contact_for(name):
        return f"Ya existe un contacto llamado «{name}»."
    upsert_contact_profile(name, email, phone, organization, role)
    return ""


def cust_favorites() -> list[str]:
    """Nombres marcados con estrella en Customer (persistidos en settings)."""
    try:
        fav = json.loads(get_setting("cust_favorites") or "[]")
    except (TypeError, ValueError):
        return []
    return [str(x) for x in fav] if isinstance(fav, list) else []


def toggle_cust_favorite(name: str) -> None:
    fav = cust_favorites()
    if name in fav:
        fav.remove(name)
    else:
        fav.append(name)
    set_setting("cust_favorites", json.dumps(fav, ensure_ascii=False))


def next_id(table: str, prefix: str, start: int) -> str:
    r = one(f"SELECT MAX(CAST(SUBSTR(id, {len(prefix) + 2}) AS INTEGER)) AS m FROM {table}")
    return f"{prefix}-{(r['m'] if r and r['m'] else start - 1) + 1}"


# ---------------------------------------------------------------------------
# Autenticación (prototipo: sesión en memoria del navegador)
# ---------------------------------------------------------------------------
def _hash_pwd(pwd: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pwd.encode("utf-8"),
                               bytes.fromhex(salt), 120_000).hex()


def _make_user_row(email: str, name: str, pwd: str, role: str) -> tuple:
    salt = secrets.token_hex(16)
    return (email.strip().lower(), name.strip(), _hash_pwd(pwd, salt), salt, role,
            now().strftime("%Y-%m-%d %H:%M"))


def create_user(email: str, name: str, pwd: str, role: str = "agent") -> None:
    row = _make_user_row(email, name, pwd, role)
    run("INSERT INTO users(email,name,password_hash,salt,role,created_at) "
        "VALUES(?,?,?,?,?,?)", row)


def auth_user(email: str, pwd: str):
    u = one("SELECT * FROM users WHERE email=? AND active=1", ((email or "").strip().lower(),))
    if not u:
        return None
    return u if _hash_pwd(pwd or "", u["salt"]) == u["password_hash"] else None


def login_screen():
    """Pantalla de acceso: única puerta de entrada a la app."""
    left, mid, right = st.columns([1, 1.15, 1])
    with mid:
        st.markdown(
            '<div style="text-align:center;margin:48px 0 22px 0">'
            '<div class="brand-logo" style="margin:0 auto 12px auto;width:44px;height:44px;'
            'border-radius:12px;font-size:1.3rem">T</div>'
            '<div style="font-size:1.35rem;font-weight:800;color:var(--ops-text)">TrazaData</div>'
            '<div style="font-size:.85rem;color:var(--ops-muted-fg)">'
            'Operaciones y trazabilidad</div></div>', unsafe_allow_html=True)
        with st.container(border=True):
            with st.form("login_form"):
                email = st.text_input("Correo", placeholder="usuario@empresa.com")
                pwd = st.text_input("Contraseña", type="password", placeholder="••••••••")
                entrar = st.form_submit_button("Iniciar sesión", type="primary",
                                               use_container_width=True)
            if entrar:
                u = auth_user(email, pwd)
                if not u:
                    st.error("Correo o contraseña incorrectos.", icon="🔒")
                else:
                    st.session_state["auth_email"] = u["email"]
                    st.session_state["auth_name"] = u["name"]
                    st.session_state["auth_role"] = u["role"]
                    st.session_state["current_user"] = u["name"]
                    st.rerun()
        st.markdown('<div style="text-align:center;font-size:.75rem;color:var(--ops-muted-fg);'
                    'margin-top:14px">El acceso lo gestiona un administrador.</div>',
                    unsafe_allow_html=True)


def _toggle_theme():
    st.session_state["theme_mode"] = "dark" if theme_type() == "light" else "light"


def logout():
    for k in ("auth_email", "auth_name", "auth_role"):
        st.session_state.pop(k, None)
    st.rerun()


def init_db():
    with tx() as c:
        c.executescript(SCHEMA)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(tasks)").fetchall()}
        if "priority" not in cols:
            c.execute("ALTER TABLE tasks ADD COLUMN priority TEXT NOT NULL DEFAULT 'Medium'")
        if "parent_id" not in cols:
            c.execute("ALTER TABLE tasks ADD COLUMN parent_id TEXT DEFAULT ''")
        # Contactos: perfil de cliente (email/organización) añadido después de la v1.
        ccols = {r["name"] for r in c.execute("PRAGMA table_info(contacts)").fetchall()}
        if "email" not in ccols:
            c.execute("ALTER TABLE contacts ADD COLUMN email TEXT DEFAULT ''")
        if "organization" not in ccols:
            c.execute("ALTER TABLE contacts ADD COLUMN organization TEXT DEFAULT ''")
        if not c.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            row = _make_user_row("macjuliog@gmail.com", "Mac Julio", "ANTILLANA2026", "admin")
            c.execute("INSERT INTO users(email,name,password_hash,salt,role,created_at) "
                      "VALUES(?,?,?,?,?,?)", row)
    if get_setting("sample_seeded") == "0":
        try:
            seed_sample_data()
        except sqlite3.IntegrityError:
            set_setting("sample_seeded", "1")
    # Contactos: equipo + clientes ya registrados. Se ejecuta al arrancar y es idempotente.
    ensure_contacts_seed()


def has_sample() -> bool:
    return bool(one("SELECT 1 AS x FROM shipments WHERE is_sample=1 LIMIT 1"))


# ---------------------------------------------------------------------------
# Servicios de dominio (sin cambios)
# ---------------------------------------------------------------------------
def add_note(entity_type, entity_id, author, body, is_sample=0):
    run("INSERT INTO notes(entity_type,entity_id,author,body,created_at,is_sample) VALUES(?,?,?,?,?,?)",
        (entity_type, str(entity_id), author, body.strip(), now().strftime("%Y-%m-%d %H:%M"), is_sample))


def create_product(sku, name, category, unit):
    return run("INSERT INTO products(sku,name,category,unit) VALUES(?,?,?,?)",
               (sku.strip().upper(), name.strip(), category.strip(), unit.strip() or "kg"))


def auto_batch_code(product_id: int, pdate: dt.date) -> str:
    p = one("SELECT sku FROM products WHERE id=?", (product_id,))
    prefix = f"LOT-{p['sku'].split('-')[0]}-{pdate:%y%m%d}-"
    n = one("SELECT COUNT(*) AS n FROM batches WHERE batch_code LIKE ?", (prefix + "%",))["n"]
    return f"{prefix}{n + 1:02d}"


def create_batch(code, product_id, qty, pdate, notes):
    code = code.strip().upper() or auto_batch_code(product_id, pdate)
    return run("INSERT INTO batches(batch_code,product_id,quantity,production_date,notes) VALUES(?,?,?,?,?)",
               (code, product_id, qty, pdate.isoformat(), notes.strip()))


def log_event(c, sid, etype, edate, notes, user, is_sample=0):
    c.execute("INSERT INTO events(shipment_id,event_type,event_date,notes,created_by,is_sample) VALUES(?,?,?,?,?,?)",
              (sid, etype, edate, notes, user, is_sample))


def create_shipment(customer, dest, carrier, order, pick_, trans, deliv, batch_ids, user):
    sid = next_id("shipments", "SHP", 1001)
    with tx() as c:
        c.execute("INSERT INTO shipments(id,customer,destination,carrier,order_date,planned_pickup,"
                  "planned_transit,planned_delivery) VALUES(?,?,?,?,?,?,?,?)",
                  (sid, customer.strip(), dest.strip(), carrier.strip(), order.isoformat(),
                   pick_.isoformat(), trans.isoformat(), deliv.isoformat()))
        for b in batch_ids:
            c.execute("INSERT INTO shipment_batches(shipment_id,batch_id) VALUES(?,?)", (sid, b))
        log_event(c, sid, "Order Created", order.isoformat(), "Envío registrado", user)
    return sid


def update_shipment(sid, customer, dest, carrier, pick_, trans, deliv):
    run("UPDATE shipments SET customer=?,destination=?,carrier=?,planned_pickup=?,planned_transit=?,"
        "planned_delivery=? WHERE id=?",
        (customer.strip(), dest.strip(), carrier.strip(), pick_.isoformat(), trans.isoformat(),
         deliv.isoformat(), sid))


def set_shipment_batches(sid, add_ids=(), remove_ids=()):
    with tx() as c:
        for b in add_ids:
            c.execute("INSERT INTO shipment_batches(shipment_id,batch_id) VALUES(?,?)", (sid, b))
        for b in remove_ids:
            c.execute("DELETE FROM shipment_batches WHERE shipment_id=? AND batch_id=?", (sid, b))


def record_event(sid, etype, edate, notes, user):
    with tx() as c:
        log_event(c, sid, etype, edate.isoformat(), notes.strip(), user)


def create_exception(shipment_id, batch_id, exc_type, desc, assignee, due, user):
    if shipment_id is None and batch_id is not None:
        r = one("SELECT shipment_id FROM shipment_batches WHERE batch_id=?", (batch_id,))
        shipment_id = r["shipment_id"] if r else None
    eid = next_id("exceptions", "EXC", 2001)
    with tx() as c:
        c.execute("INSERT INTO exceptions(id,shipment_id,batch_id,exc_type,description,status,assignee,"
                  "created_date,due_date) VALUES(?,?,?,?,?,'Open',?,?,?)",
                  (eid, shipment_id, batch_id, exc_type, desc.strip(), assignee,
                   today().isoformat(), due.isoformat()))
        if shipment_id:
            log_event(c, shipment_id, "Exception Raised", today().isoformat(), f"{eid}: {L(exc_type)}", user)
    return eid


def update_exception(eid, exc_type, desc, status, assignee, due, resolution_notes, user):
    cur = one("SELECT * FROM exceptions WHERE id=?", (eid,))
    resolved_at = cur["resolved_at"]
    with tx() as c:
        if status == "Resolved" and cur["status"] != "Resolved":
            resolved_at = now().strftime("%Y-%m-%d %H:%M")
            if cur["shipment_id"]:
                log_event(c, cur["shipment_id"], "Exception Resolved", today().isoformat(),
                          f"{eid}: {L(exc_type)}", user)
        elif status != "Resolved":
            resolved_at = None
        c.execute("UPDATE exceptions SET exc_type=?,description=?,status=?,assignee=?,due_date=?,"
                  "resolution_notes=?,resolved_at=? WHERE id=?",
                  (exc_type, desc.strip(), status, assignee, due.isoformat(),
                   resolution_notes.strip(), resolved_at, eid))


def create_task(title, desc, ttype, mode, blocked_by, assignee, exception_id, shipment_id,
                scheduled: dt.date, due_at: dt.datetime, priority: str = "Medium",
                parent_id: str = ""):
    if exception_id:
        e = one("SELECT shipment_id FROM exceptions WHERE id=?", (exception_id,))
        shipment_id = e["shipment_id"] or shipment_id
    tid = next_id("tasks", "TSK", 3001)
    run("INSERT INTO tasks(id,title,description,task_type,mode,blocked_by,assignee,status,priority,"
        "exception_id,shipment_id,scheduled_date,due_at,created_at,parent_id) "
        "VALUES(?,?,?,?,?,?,?,'To Do',?,?,?,?,?,?,?)",
        (tid, title.strip(), desc.strip(), ttype, mode,
         blocked_by.strip() if mode == "Passive" else "",
         assignee, priority, exception_id, shipment_id, scheduled.isoformat(),
         due_at.strftime("%Y-%m-%d %H:%M"), now().strftime("%Y-%m-%d %H:%M"),
         (parent_id or "")))
    return tid


def update_task(tid, title, desc, ttype, mode, blocked_by, assignee, status, scheduled, due_at,
                priority: str | None = None):
    cur = one("SELECT status, completed_at, priority FROM tasks WHERE id=?", (tid,))
    completed = cur["completed_at"]
    if status == "Done" and cur["status"] != "Done":
        completed = now().strftime("%Y-%m-%d %H:%M")
    elif status != "Done":
        completed = None
    prio = priority or cur["priority"] or "Medium"
    run("UPDATE tasks SET title=?,description=?,task_type=?,mode=?,blocked_by=?,assignee=?,status=?,"
        "priority=?,scheduled_date=?,due_at=?,completed_at=? WHERE id=?",
        (title.strip(), desc.strip(), ttype, mode,
         blocked_by.strip() if mode == "Passive" else "",
         assignee, status, prio, scheduled.isoformat(),
         due_at.strftime("%Y-%m-%d %H:%M"), completed, tid))


def mark_task_done(tid: str):
    tk = one("SELECT * FROM tasks WHERE id=?", (tid,))
    if not tk or tk["status"] == "Done":
        return
    update_task(tid, tk["title"], tk["description"] or "", tk["task_type"], tk["mode"], tk["blocked_by"] or "",
                tk["assignee"], "Done", parse_date(tk["scheduled_date"]), parse_dt(tk["due_at"]))
    flash(f"Tarea {tid} marcada como Hecha.")


def remove_sample_data():
    with tx() as c:
        c.execute("DELETE FROM shipments WHERE is_sample=1")
        c.execute("DELETE FROM exceptions WHERE is_sample=1")
        c.execute("DELETE FROM tasks WHERE is_sample=1")
        c.execute("DELETE FROM batches WHERE is_sample=1")
        c.execute("DELETE FROM products WHERE is_sample=1 AND id NOT IN (SELECT product_id FROM batches)")
        c.execute("DELETE FROM events WHERE is_sample=1")
        c.execute("DELETE FROM notes WHERE is_sample=1")
        c.execute("DELETE FROM notes WHERE entity_type='shipment' AND entity_id NOT IN (SELECT id FROM shipments)")
        c.execute("DELETE FROM notes WHERE entity_type='exception' AND entity_id NOT IN (SELECT id FROM exceptions)")
        c.execute("DELETE FROM notes WHERE entity_type='batch' AND entity_id NOT IN "
                  "(SELECT CAST(id AS TEXT) FROM batches)")
    set_setting("sample_seeded", "1")


# ---------------------------------------------------------------------------
# Datos de ejemplo (sin cambios)
# ---------------------------------------------------------------------------
def seed_sample_data():
    t = today()

    def d(n):
        return (t + dt.timedelta(days=n)).isoformat()

    def at(n, hm):
        return f"{d(n)} {hm}"

    nowts = now().strftime("%Y-%m-%d %H:%M")
    products = [
        ("AVO-HASS", "Aguacate Hass", "Producto fresco", "kg"),
        ("BAN-CAV", "Banano Cavendish", "Producto fresco", "kg"),
        ("COF-SPE", "Café especial (verde)", "Café", "kg"),
        ("ROS-FRE", "Rosas cortadas (Freedom)", "Flores", "tallos"),
        ("PIN-GLD", "Piña Gold", "Producto fresco", "kg"),
    ]
    batches = [
        ("LOT-AVO-2411-A", "AVO-HASS", 4200, -18), ("LOT-AVO-2411-B", "AVO-HASS", 3800, -17),
        ("LOT-BAN-2411-A", "BAN-CAV", 18000, -16), ("LOT-BAN-2411-B", "BAN-CAV", 17500, -15),
        ("LOT-COF-2411-A", "COF-SPE", 9600, -30), ("LOT-COF-2411-B", "COF-SPE", 7200, -28),
        ("LOT-ROS-2411-A", "ROS-FRE", 24000, -9), ("LOT-ROS-2411-B", "ROS-FRE", 21000, -8),
        ("LOT-PIN-2411-A", "PIN-GLD", 12000, -6), ("LOT-PIN-2411-B", "PIN-GLD", 11000, -5),
        ("LOT-COF-2412-A", "COF-SPE", 8400, -4), ("LOT-AVO-2412-A", "AVO-HASS", 3900, -3),
    ]
    shipments = [
        ("SHP-1001", "Nordic Fresh AB", "Rotterdam, NL", "Maersk Reefer", -26, -24, -22, -8),
        ("SHP-1002", "Pacific Grocers Inc", "Miami, US", "DHL Global Forwarding", -20, -18, -17, -4),
        ("SHP-1003", "Alpine Importers GmbH", "Hamburgo, DE", "Hapag-Lloyd", -14, -12, -10, -2),
        ("SHP-1004", "Sakura Flowers KK", "Tokio, JP", "Air Cargo Express", -8, -6, -5, 3),
        ("SHP-1005", "Gulf Markets LLC", "Dubái, AE", "Emirates SkyCargo", -4, -1, 0, 6),
        ("SHP-1006", "Cafe du Port SARL", "Le Havre, FR", "CMA CGM", -1, 3, 5, 21),
    ]
    links = {"SHP-1001": ["LOT-COF-2411-A", "LOT-COF-2411-B"], "SHP-1002": ["LOT-BAN-2411-A", "LOT-BAN-2411-B"],
             "SHP-1003": ["LOT-AVO-2411-A", "LOT-AVO-2411-B"], "SHP-1004": ["LOT-ROS-2411-A", "LOT-ROS-2411-B"],
             "SHP-1005": ["LOT-PIN-2411-A"], "SHP-1006": ["LOT-PIN-2411-B"]}
    milestones = {
        "SHP-1001": {"Picked Up": -24, "In Transit": -22, "Delivered": -8},
        "SHP-1002": {"Picked Up": -17, "In Transit": -15, "Delivered": -1},
        "SHP-1003": {"Picked Up": -11, "In Transit": -9},
        "SHP-1004": {"Picked Up": -6, "In Transit": -5},
        "SHP-1005": {}, "SHP-1006": {},
    }
    exceptions = [
        ("EXC-2001", "SHP-1003", None, "Customs hold", "Carga retenida en el puerto de Hamburgo a la espera de los documentos de aranceles.",
         "Open", "Customs Team", -3, 1 - 2, None, ""),
        ("EXC-2002", "SHP-1003", "LOT-AVO-2411-B", "Quantity mismatch",
         "El conteo en puerto muestra 120 kg menos que la lista de empaque.", "In Progress", "Ana Rivera", -2, 1, None, ""),
        ("EXC-2003", "SHP-1004", None, "Temperature deviation",
         "El registrador marca 3 horas fuera del rango permitido durante el traslado en el aeropuerto.",
         "Open", "Luis Pérez", -1, 2, None, ""),
        ("EXC-2004", "SHP-1002", None, "Carrier delay", "El transportista perdió la conexión en Panamá.",
         "Resolved", "Luis Pérez", -6, -1, nowts, "Nueva fecha estimada confirmada, cliente informado y documentos reemitidos."),
        ("EXC-2005", "SHP-1001", None, "Documentation missing", "Falta el certificado de origen al momento de la reserva.",
         "Resolved", "Marta Gómez", -23, -22, at(-21, "10:00"), "Certificado emitido y cargado."),
        ("EXC-2006", "SHP-1005", None, "Documentation missing", "El certificado fitosanitario aún no ha sido emitido.",
         "Open", "Marta Gómez", -1, 4, None, ""),
        ("EXC-2007", None, "LOT-AVO-2412-A", "Quality issue", "Se encontraron manchas en la cáscara en el muestreo de rutina.",
         "Open", "Quality Team", -1, 3, None, ""),
    ]
    tasks = [
        ("TSK-3001", "Gestionar la liberación aduanera de SHP-1003", "Customs follow-up", "Passive",
         "Agente de aduanas en Hamburgo", "Marta Gómez", "In Progress", "EXC-2001", "SHP-1003", -1, (-1, "17:00"), -3, None),
        ("TSK-3002", "Reconteo del lote LOT-AVO-2411-B en puerto", "Count verification", "Active", "",
         "Ana Rivera", "In Progress", "EXC-2002", "SHP-1003", 0, (0, "18:00"), -2, None),
        ("TSK-3003", "Subir la lista de empaque corregida", "Documentation", "Active", "",
         "Ana Rivera", "To Do", "EXC-2002", "SHP-1003", 1, (1, "12:00"), -2, None),
        ("TSK-3004", "Solicitar al transportista los datos del registrador de temperatura", "Carrier follow-up", "Passive",
         "Mesa de operaciones de Air Cargo Express", "Luis Pérez", "To Do", "EXC-2003", "SHP-1004", 0, (1, "10:00"), -1, None),
        ("TSK-3005", "Inspeccionar la carga a su llegada a Tokio", "Quality check", "Active", "",
         "Luis Pérez", "To Do", "EXC-2003", "SHP-1004", 2, (2, "09:00"), -1, None),
        ("TSK-3006", "Obtener el certificado fitosanitario faltante", "Documentation", "Passive",
         "Autoridad agrícola (ICA)", "Marta Gómez", "To Do", "EXC-2006", "SHP-1005", 2, (4, "15:00"), -1, None),
        ("TSK-3007", "Confirmar nuevo horario de recogida con el transportista", "Carrier follow-up", "Active", "",
         "Ana Rivera", "To Do", None, "SHP-1005", 0, (0, "12:00"), -1, None),
        ("TSK-3008", "Muestreo de calidad del lote LOT-AVO-2412-A", "Quality check", "Active", "",
         "Quality Team", "To Do", "EXC-2007", None, 1, (3, "11:00"), -1, None),
        ("TSK-3009", "Enviar aviso de retraso a Pacific Grocers", "Customer communication", "Active", "",
         "Ana Rivera", "Done", "EXC-2004", "SHP-1002", -4, (-3, "14:00"), -6, at(-3, "13:30")),
        ("TSK-3010", "Conciliación final de conteos de SHP-1002", "Count verification", "Active", "",
         "Luis Pérez", "Done", "EXC-2004", "SHP-1002", -1, (-1, "16:00"), -2, at(-1, "15:10")),
        ("TSK-3011", "Preparar los documentos de exportación de SHP-1006", "Documentation", "Active", "",
         UNASSIGNED, "To Do", None, "SHP-1006", 2, (2, "16:00"), -1, None),
        ("TSK-3012", "Programar la recogida refrigerada de SHP-1006", "Carrier follow-up", "Active", "",
         UNASSIGNED, "To Do", None, "SHP-1006", 3, (3, "09:00"), -1, None),
        ("TSK-3013", "Conciliar el conteo de paletas de SHP-1004", "Count verification", "Active", "",
         "Ana Rivera", "To Do", None, "SHP-1004", 1, (2, "13:00"), -2, None),
        ("TSK-3014", "Preautorización aduanera de SHP-1006 con el agente", "Customs follow-up", "Passive",
         "Agente de aduanas en Francia", "Customs Team", "To Do", None, "SHP-1006", 5, (8, "12:00"), -1, None),
        ("TSK-3015", "Archivar los documentos de SHP-1001", "Documentation", "Active", "",
         "Marta Gómez", "Done", None, "SHP-1001", -7, (-6, "12:00"), -8, at(-6, "11:00")),
    ]
    with tx() as c:
        c.executemany("INSERT INTO products(sku,name,category,unit,is_sample) VALUES(?,?,?,?,1)", products)
        pid = {r["sku"]: r["id"] for r in c.execute("SELECT id, sku FROM products")}
        for code, sku, qty, off in batches:
            c.execute("INSERT INTO batches(batch_code,product_id,quantity,production_date,is_sample) "
                      "VALUES(?,?,?,?,1)", (code, pid[sku], qty, d(off)))
        bid = {r["batch_code"]: r["id"] for r in c.execute("SELECT id, batch_code FROM batches")}
        for sid, cust, dest, car, o, p, tr, dl in shipments:
            c.execute("INSERT INTO shipments(id,customer,destination,carrier,order_date,planned_pickup,"
                      "planned_transit,planned_delivery,is_sample) VALUES(?,?,?,?,?,?,?,?,1)",
                      (sid, cust, dest, car, d(o), d(p), d(tr), d(dl)))
            log_event(c, sid, "Order Created", d(o), "Envío registrado", "Ejemplo", 1)
            for code in links[sid]:
                c.execute("INSERT INTO shipment_batches(shipment_id,batch_id) VALUES(?,?)", (sid, bid[code]))
            for etype, off in milestones[sid].items():
                log_event(c, sid, etype, d(off), "", "Ejemplo", 1)
        for eid, sid, bcode, etype, desc, status, who, cr, due, res, rnotes in exceptions:
            c.execute("INSERT INTO exceptions(id,shipment_id,batch_id,exc_type,description,status,assignee,"
                      "created_date,due_date,resolved_at,resolution_notes,is_sample) VALUES(?,?,?,?,?,?,?,?,?,?,?,1)",
                      (eid, sid, bid[bcode] if bcode else None, etype, desc, status, who, d(cr), d(due), res, rnotes))
            if sid:
                log_event(c, sid, "Exception Raised", d(cr), f"{eid}: {L(etype)}", "Ejemplo", 1)
                if res:
                    log_event(c, sid, "Exception Resolved", res[:10], f"{eid}: {L(etype)}", "Ejemplo", 1)
        for tid, title, ttype, mode, blocked, who, status, exc, ship, sch, due, cr, comp in tasks:
            c.execute("INSERT INTO tasks(id,title,description,task_type,mode,blocked_by,assignee,status,"
                      "exception_id,shipment_id,scheduled_date,due_at,created_at,completed_at,is_sample) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
                      (tid, title, "", ttype, mode, blocked, who, status, exc, ship, d(sch),
                       at(*due), at(cr, "09:00"), comp))
        notes = [
            ("team", "", "Luis Pérez", "La carga aérea a Tokio está ajustada esta semana: confirmar cupos con dos días de anticipación.", -2),
            ("team", "", "Marta Gómez", "Los certificados del ICA ahora tardan 3 días hábiles en lugar de 2.", -1),
            ("team", "", "Ana Rivera", "La revisión semanal de excepciones es el jueves en la mañana.", 0),
            ("shipment", "SHP-1003", "Ana Rivera", "El agente espera la liberación en 48 h cuando lleguen los documentos de aranceles.", -1),
            ("shipment", "SHP-1004", "Luis Pérez", "El consignatario pidió un reporte de temperatura junto con la entrega.", 0),
        ]
        for et, eid, author, body, off in notes:
            c.execute("INSERT INTO notes(entity_type,entity_id,author,body,created_at,is_sample) "
                      "VALUES(?,?,?,?,?,1)", (et, eid, author, body, at(off, "09:30")))
        c.execute("INSERT INTO settings(key,value) VALUES('sample_seeded','1') "
                  "ON CONFLICT(key) DO UPDATE SET value='1'")


# ---------------------------------------------------------------------------
# Validaciones (sin cambios)
# ---------------------------------------------------------------------------
def v_product(sku, name):
    e = []
    if not sku.strip():
        e.append(("sku", "El SKU es obligatorio."))
    elif one("SELECT 1 AS x FROM products WHERE UPPER(sku)=UPPER(?)", (sku.strip(),)):
        e.append(("sku", "Ya existe un producto con este SKU."))
    if not name.strip():
        e.append(("name", "El nombre del producto es obligatorio."))
    return e


def v_batch(code, product_id, qty, pdate):
    e = []
    if product_id is None:
        e.append(("product", "Selecciona un producto (registra uno primero si la lista está vacía)."))
    if qty <= 0:
        e.append(("qty", "La cantidad debe ser mayor que 0."))
    if pdate > today():
        e.append(("pdate", "La fecha de producción no puede ser futura."))
    if code.strip() and one("SELECT 1 AS x FROM batches WHERE UPPER(batch_code)=UPPER(?)", (code.strip(),)):
        e.append(("code", "Ya existe un lote con este código."))
    return e


def v_shipment(customer, dest, order, pick_, trans, deliv):
    e = []
    if not customer.strip():
        e.append(("customer", "El cliente es obligatorio."))
    if not dest.strip():
        e.append(("dest", "El destino es obligatorio."))
    if order > today():
        e.append(("order", "La fecha del pedido no puede ser futura."))
    if not (order <= pick_ <= trans <= deliv):
        e.append(("dates", "Las fechas planificadas deben seguir este orden: pedido, recogida, tránsito, entrega."))
    return e


def v_event(etype, edate, ms, order_date):
    e = []
    if edate > today():
        e.append(("edate", "La fecha del evento no puede ser futura."))
    if edate < order_date:
        e.append(("edate", "La fecha del evento no puede ser anterior a la fecha del pedido."))
    if etype in MILESTONES:
        if etype in ms:
            e.append(("etype", f"El hito '{L(etype)}' ya está registrado para este envío."))
        prev = MILESTONES[MILESTONES.index(etype) - 1]
        if prev not in ms:
            e.append(("etype", f"Registra primero el hito '{L(prev)}'."))
        elif edate < ms[prev]:
            e.append(("edate", f"'{L(etype)}' no puede ser anterior a '{L(prev)}' ({fdate(ms[prev])})."))
    return e


def v_exception(shipment_id, batch_id, desc, due):
    e = []
    if shipment_id is None and batch_id is None:
        e.append(("link", "Vincula la excepción a un envío, a un lote o a ambos."))
    if shipment_id and batch_id and not one(
            "SELECT 1 AS x FROM shipment_batches WHERE shipment_id=? AND batch_id=?", (shipment_id, batch_id)):
        e.append(("link", "El lote seleccionado no pertenece al envío seleccionado."))
    if len(desc.strip()) < 5:
        e.append(("desc", "Describe la excepción (mínimo 5 caracteres)."))
    if due < today():
        e.append(("due", "La fecha límite no puede estar en el pasado."))
    return e


def v_task(title, mode, blocked_by, scheduled, due_date, exception_id, shipment_id, is_new=True):
    e = []
    if not title.strip():
        e.append(("title", "El título de la tarea es obligatorio."))
    if mode == "Passive" and not blocked_by.strip():
        e.append(("blocked", "Las tareas pasivas deben indicar quién o qué las bloquea."))
    if scheduled > due_date:
        e.append(("dates", "La fecha programada no puede ser posterior a la fecha límite."))
    if is_new and due_date < today():
        e.append(("dates", "La fecha límite no puede estar en el pasado."))
    if exception_id and shipment_id:
        ex = one("SELECT shipment_id FROM exceptions WHERE id=?", (exception_id,))
        if ex and ex["shipment_id"] and ex["shipment_id"] != shipment_id:
            e.append(("link", "La excepción seleccionada pertenece a otro envío."))
    return e


# ---------------------------------------------------------------------------
# Consultas y cálculos (sin cambios)
# ---------------------------------------------------------------------------
def milestones() -> dict:
    df = q("SELECT shipment_id, event_type, MIN(event_date) AS d FROM events "
           "WHERE event_type IN (?,?,?,?) GROUP BY shipment_id, event_type", tuple(MILESTONES))
    out: dict = {}
    for r in df.itertuples():
        out.setdefault(r.shipment_id, {})[r.event_type] = parse_date(r.d)
    return out


def shipment_status(ms: dict) -> str:
    for m in reversed(MILESTONES):
        if m in ms:
            return m
    return "Order Created"


def stage_rows(ship: dict, ms: dict) -> list[dict]:
    t = today()
    plan = [("Picked Up", ship["planned_pickup"]), ("In Transit", ship["planned_transit"]),
            ("Delivered", ship["planned_delivery"])]
    rows = []
    for stage, p in plan:
        planned, actual = parse_date(p), ms.get(stage)
        if actual:
            var = (actual - planned).days
            delay, basis, end = max(var, 0), (B_LATE if var > 0 else B_ON), actual
        elif planned < t:
            delay = (t - planned).days
            var, basis, end = delay, B_POT, t
        else:
            delay, var, basis, end = 0, 0, B_PEND, planned
        rows.append({"Shipment": ship["id"], "Stage": stage, "Planned": pd.Timestamp(planned),
                     "Actual": pd.Timestamp(actual) if actual else pd.NaT, "End": pd.Timestamp(end),
                     "Delay (days)": delay, "Variance (days)": var, "Basis": basis})
    return rows


def overall_delay(rows: list[dict]) -> tuple[int, str]:
    final = rows[-1]
    if pd.notna(final["Actual"]):
        return final["Delay (days)"], "Real"
    d = max(r["Delay (days)"] for r in rows)
    return d, ("Potencial (vs hoy o retraso acumulado)" if d else "Según plan")


def qty_by_shipment() -> dict:
    df = q("SELECT sb.shipment_id, p.unit, SUM(b.quantity) AS qty FROM shipment_batches sb "
           "JOIN batches b ON b.id=sb.batch_id JOIN products p ON p.id=b.product_id GROUP BY sb.shipment_id, p.unit")
    out: dict = {}
    for r in df.itertuples():
        out.setdefault(r.shipment_id, []).append(f"{fnum(r.qty)} {r.unit}")
    return {k: " + ".join(v) for k, v in out.items()}


def df_shipments() -> pd.DataFrame:
    df = q("SELECT s.*, "
           "(SELECT COUNT(*) FROM shipment_batches sb WHERE sb.shipment_id=s.id) AS n_batches, "
           "(SELECT COUNT(*) FROM exceptions e WHERE e.shipment_id=s.id AND e.status!='Resolved') AS open_exc "
           "FROM shipments s ORDER BY s.order_date DESC, s.id DESC")
    ms, qty = milestones(), qty_by_shipment()
    statuses, delays, quantities = [], [], []
    for r in df.to_dict("records"):
        m = ms.get(r["id"], {})
        statuses.append(shipment_status(m))
        delays.append(overall_delay(stage_rows(r, m))[0])
        quantities.append(qty.get(r["id"], "-"))
    df["status"], df["overall_delay"], df["quantity"] = statuses, delays, quantities
    return df


def df_batches() -> pd.DataFrame:
    return q("SELECT b.id, b.batch_code, b.quantity, b.production_date, b.notes, b.is_sample, "
             "p.id AS product_id, p.sku, p.name AS product, p.unit, p.category, sb.shipment_id "
             "FROM batches b JOIN products p ON p.id=b.product_id "
             "LEFT JOIN shipment_batches sb ON sb.batch_id=b.id ORDER BY b.production_date DESC, b.batch_code")


def df_exceptions() -> pd.DataFrame:
    return q("SELECT e.*, b.batch_code FROM exceptions e LEFT JOIN batches b ON b.id=e.batch_id "
             "ORDER BY e.created_date DESC, e.id DESC")


def due_label(delta: dt.timedelta) -> str:
    secs = int(abs(delta.total_seconds()))
    days, hours, mins = secs // 86400, (secs % 86400) // 3600, (secs % 3600) // 60
    if days >= 1:
        return f"{days} d {hours} h" if days < 3 else f"{days} d"
    return f"{hours} h {mins} min" if hours else f"{mins} min"


def task_due_html(due_at: str, status: str, window_days: int) -> str:
    if status == "Done":
        return status_badge("Completada")
    due = parse_dt(due_at)
    delta = due - now()
    if delta.total_seconds() < 0:
        b = badge("Vencida hace " + due_label(delta), RED)
    elif delta <= dt.timedelta(days=window_days):
        b = badge("Vence en " + due_label(delta), YELLOW)
    else:
        b = badge("Vence en " + due_label(delta))
    return f'{b}<div class="muted">{due.day:02d} {MESES_ABR[due.month - 1]}, {due:%H:%M}</div>'


def exc_due_html(due_date: str, status: str, window_days: int) -> str:
    if status == "Resolved":
        return status_badge("Resuelta")
    due = parse_date(due_date)
    days = (due - today()).days
    if days < 0:
        return badge(f"Vencida hace {-days} d", RED)
    if days <= window_days:
        return badge("Vence hoy" if days == 0 else f"Vence en {days} d", YELLOW)
    return badge(f"Vence {fdate(due)}")


# ---------------------------------------------------------------------------
# Componentes de interfaz reutilizables
# ---------------------------------------------------------------------------
def kpi(col, value, label, accent, sub, icon: str = "•"):
    """KPI card blanca con icono en pastel, cifra destacada y descripción secundaria."""
    col.markdown(
        f'<div class="kpi">'
        f'<div class="kpi-head"><div class="kpi-ico">{icon}</div></div>'
        f'<div class="kpi-n">{value}</div>'
        f'<div class="kpi-l">{esc(label)}</div>'
        f'<div class="kpi-s">{esc(sub)}</div>'
        f'</div>',
        unsafe_allow_html=True)

def page_header_actions(title: str, actions_slot=None):
    """Header con título a la izquierda y hueco a la derecha para acciones (botones)."""
    left, right = st.columns([3, 2], vertical_alignment="center")
    left.markdown(f'<div class="page-title">{esc(title)}</div>', unsafe_allow_html=True)
    if actions_slot is not None:
        with right:
            actions_slot()


def kpi_trend_card(col, title: str, value: str, trend_pct: float | None,
                   compare_text: str = "Comparado con el mes anterior"):
    """KPI con micro-trend tipo píldora y flecha (como en la referencia)."""
    if trend_pct is None:
        trend_html = '<span class="kpi-trend flat">— sin comparación</span>'
    elif trend_pct < 0:
        trend_html = f'<span class="kpi-trend down">▼ {abs(trend_pct):.0f}%</span>'
    elif trend_pct > 0:
        trend_html = f'<span class="kpi-trend up">▲ {trend_pct:.0f}%</span>'
    else:
        trend_html = '<span class="kpi-trend flat">— 0%</span>'
    col.markdown(
        f'<div class="kpi-card">'
        f'<div class="kpi-title">{esc(title)}</div>'
        f'<div class="kpi-row"><div class="kpi-value">{value}</div>{trend_html}</div>'
        f'<div class="kpi-compare">{esc(compare_text)}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def dash_card_open(title: str, subtitle: str | None = None):
    """Devuelve un contexto de tarjeta blanca con título; el cuerpo lo dibuja el caller."""
    header = f'<div class="dash-card-title">{esc(title)}</div>'
    if subtitle:
        header += f'<div class="muted" style="margin-top:2px">{esc(subtitle)}</div>'
    st.markdown(f'<div class="dash-card"><div class="dash-card-h">{header}</div>',
                unsafe_allow_html=True)


def dash_card_close():
    st.markdown("</div>", unsafe_allow_html=True)


def page_header(title: str, subtitle: str = ""):
    """Cabecera de página con título prominente, subtítulo y búsqueda global alineada a la derecha.

    Es el ÚNICO lugar donde se crea el widget con key="hub_search". El sidebar muestra
    un reflejo no-widget del mismo estado (ver render_sidebar).
    """
    c1, c2 = st.columns([3, 2], vertical_alignment="center")
    with c1:
        st.markdown(f'<div class="page-title">{esc(title)}</div>'
                    + (f'<div class="page-sub">{esc(subtitle)}</div>' if subtitle else ""),
                    unsafe_allow_html=True)
    c2.text_input("Búsqueda global", key="hub_search", placeholder="Buscar envío, lote o excepción…",
                  label_visibility="collapsed", on_change=goto, args=("Resolution Hub",))


def timeline_html(ship_id: str) -> str:
    ms = milestones().get(ship_id, {})
    exc = q("SELECT created_date, status, resolved_at FROM exceptions WHERE shipment_id=?", (ship_id,))
    steps = []
    for name in ["Order Created", "Picked Up", "In Transit"]:
        d = ms.get(name)
        steps.append((STAGE_ES[name], fdate(d) if d else "Pendiente", "var(--ops-accent)" if d else None))
    if exc.empty:
        steps += [(STAGE_ES["Exception"], "Ninguna", "var(--ops-gray)"),
                  (STAGE_ES["Resolved"], "No aplica", "var(--ops-gray)")]
    else:
        steps.append((STAGE_ES["Exception"], fdate(exc.created_date.min()), "var(--ops-red)"))
        if (exc.status == "Resolved").all():
            steps.append((STAGE_ES["Resolved"], fdate(exc.resolved_at.max()), "var(--ops-green)"))
        else:
            steps.append((STAGE_ES["Resolved"], "Pendiente", None))
    cells = []
    for name, date, color in steps:
        style = (f"background:{color};border-color:{color}" if color
                 else "background:transparent;border-color:var(--ops-border)")
        cells.append(f'<li><div class="tl-dot" style="{style}" aria-hidden="true"></div>'
                     f'<div><div class="tl-name">{name}</div><div class="muted">{date}</div></div></li>')
    return '<ol class="tl" aria-label="Línea de tiempo del envío">' + "".join(cells) + "</ol>"


def render_table(headers: list[str], rows: list[tuple[str, list[str]]], sorted_header: str | None = None,
                 sort_text: str | None = None, ascending: bool = True, label: str = "Tabla"):
    arrow = "▲" if ascending else "▼"
    ths = []
    for h in headers:
        if h == sorted_header:
            ths.append(f'<th scope="col" class="sorted">{h} <span class="muted">({sort_text or h} {arrow})</span></th>')
        else:
            ths.append(f'<th scope="col">{h}</th>')
    trs = "".join(f'<tr class="{cls}">' + "".join(f"<td>{c}</td>" for c in cells) + "</tr>" for cls, cells in rows)
    st.markdown(f'<div class="ops-scroll" role="region" aria-label="{esc(label)}" tabindex="0">'
                f'<table class="ops-table"><caption class="sr-only">{esc(label)}</caption>'
                f'<thead><tr>{"".join(ths)}</tr></thead><tbody>{trs}</tbody></table></div>', unsafe_allow_html=True)


def notes_panel(entity_type: str, entity_id, form: str, limit: int = 8):
    notes = q("SELECT * FROM notes WHERE entity_type=? AND entity_id=? ORDER BY created_at DESC, id DESC LIMIT ?",
              (entity_type, str(entity_id), limit))
    fs = Slots()
    with st.form(fk(form)):
        body = field(fs, "body", None, "text_area", "Nueva nota", height=80, key=fk(form, "body"),
                     placeholder="Escribe una nota para el equipo")
        ok = st.form_submit_button("Agregar nota", type="primary")
        fs.end()
    if ok and not fs.show([] if body.strip() else [("body", "Escribe algo antes de guardar la nota.")]):
        with saving():
            add_note(entity_type, entity_id, st.session_state.current_user, body)
        flash("Nota agregada.")
        bump(form)
        st.rerun()
    if notes.empty:
        st.markdown('<div class="muted">Aún no hay notas.</div>', unsafe_allow_html=True)
    for n in notes.itertuples():
        st.markdown(f'<div class="note"><b>{esc(n.author)}</b> <span class="muted">{esc(n.created_at)}</span> '
                    f'{src_badge(n.is_sample)}<br>{esc(n.body)}</div>', unsafe_allow_html=True)


def exception_list(df: pd.DataFrame, prefix: str, empty=None):
    window = int(get_setting("at_risk_days"))
    if df.empty:
        if empty:
            empty_state(*empty)
        else:
            st.markdown('<div class="muted">No hay excepciones para mostrar.</div>', unsafe_allow_html=True)
        return
    for r in df.itertuples():
        with st.container(border=True):
            a, b = st.columns([3.2, 1.4])
            ref = " | ".join(x for x in [r.shipment_id, getattr(r, "batch_code", None)] if x)
            a.markdown(f'<b>{esc(r.id)}</b> {status_badge(L(r.status))} {src_badge(r.is_sample)}'
                       f'<div>{esc(L(r.exc_type))}: {esc(r.description)}</div>'
                       f'<div class="muted">Responsable: {esc(L(r.assignee))} | {esc(ref)}</div>',
                       unsafe_allow_html=True)
            with b:
                st.markdown(exc_due_html(r.due_date, r.status, window), unsafe_allow_html=True)
                st.button("Abrir excepción", key=f"{prefix}_{r.id}", on_click=goto, args=("Exceptions",),
                          kwargs={"sel_exception": r.id, "exc_view": "detail"})
                if r.shipment_id:
                    st.button(f"Ver envío {r.shipment_id}", key=f"{prefix}_{r.id}_s", on_click=goto,
                              args=("Shipments",), kwargs={"sel_shipment": r.shipment_id, "ship_view": "detail"})


def task_cards(df: pd.DataFrame, prefix: str, window: int):
    for r in df.itertuples():
        with st.container(border=True):
            a, b = st.columns([3.2, 1.4])
            links = " | ".join(x for x in [r.exception_id, r.shipment_id] if x)
            blocked = f'<div class="muted">Bloqueada por: {esc(r.blocked_by)}</div>' if r.mode == "Passive" else ""
            a.markdown(f'<b>{esc(r.title)}</b> {status_badge(L(r.mode))} {status_badge(L(r.status))}'
                       f'<div class="muted">{esc(r.id)} | {esc(L(r.task_type))} | {esc(links)}</div>{blocked}',
                       unsafe_allow_html=True)
            with b:
                st.markdown(task_due_html(r.due_at, r.status, window), unsafe_allow_html=True)
                st.button("Marcar tarea como Hecha", key=f"{prefix}_{r.id}_done", on_click=mark_task_done, args=(r.id,))
                st.button("Abrir tarea", key=f"{prefix}_{r.id}_open", on_click=goto, args=("Tasks",),
                          kwargs={"sel_task": r.id, "task_view": "list"})


# ---------------------------------------------------------------------------
# Formularios y diálogos (sin cambios funcionales; solo estética)
# ---------------------------------------------------------------------------
def exception_form(form: str, shipment_id: str | None = None, batch_id: int | None = None):
    ships = q("SELECT id, customer FROM shipments ORDER BY id DESC")
    ship_label = {r.id: f"{r.id} | {r.customer}" for r in ships.itertuples()}
    if shipment_id:
        bdf = q("SELECT b.id, b.batch_code, sb.shipment_id FROM batches b JOIN shipment_batches sb "
                "ON sb.batch_id=b.id WHERE sb.shipment_id=? ORDER BY b.batch_code", (shipment_id,))
    else:
        bdf = q("SELECT b.id, b.batch_code, sb.shipment_id FROM batches b LEFT JOIN shipment_batches sb "
                "ON sb.batch_id=b.id ORDER BY b.batch_code")
    batch_label = {r.id: f"{r.batch_code}" + (f" ({r.shipment_id})" if r.shipment_id else " (sin enviar)")
                   for r in bdf.itertuples()}
    fs = Slots()
    with st.form(fk(form)):
        if shipment_id:
            sid = shipment_id
            st.markdown(f"**Envío vinculado:** {esc(shipment_id)}")
        elif batch_id:
            sid = None
            st.markdown("**Lote vinculado:** " + esc(one("SELECT batch_code FROM batches WHERE id=?", (batch_id,))["batch_code"]))
        else:
            sid = field(fs, "link", None, "selectbox", "Envío (opcional)", [None] + list(ships.id),
                        format_func=lambda x: "Ninguno" if x is None else ship_label[x], key=fk(form, "ship"))
        if batch_id:
            bid = batch_id
        else:
            bid = st.selectbox("Lote (opcional)", [None] + list(bdf.id),
                               format_func=lambda x: "Ninguno" if x is None else batch_label[x], key=fk(form, "batch"))
            if shipment_id:
                fs.at("link")
        etype = st.selectbox("Tipo de excepción", EXC_TYPES, format_func=L, key=fk(form, "type"))
        desc = field(fs, "desc", None, "text_area", "Descripción", key=fk(form, "desc"),
                     placeholder="Qué ocurrió y qué se necesita para resolverlo")
        c1, c2 = st.columns(2)
        assignee = c1.selectbox("Responsable", assignee_options(), format_func=L, key=fk(form, "who"))
        due = field(fs, "due", c2, "date_input", "Fecha límite", value=today() + dt.timedelta(days=3),
                    key=fk(form, "due"))
        ok = st.form_submit_button("Registrar excepción", type="primary")
        fs.end()
    if ok and not fs.show(v_exception(sid, bid, desc, due)):
        with saving():
            eid = create_exception(sid, bid, etype, desc, assignee, due, st.session_state.current_user)
        flash(f"Excepción {eid} registrada.")
        bump(form)
        st.session_state["_set_sel_exception"] = eid
        st.rerun()


def task_form(form: str, exception_id: str | None = None, shipment_id: str | None = None,
              scheduled_default: dt.date | None = None, assignee_default: str | None = None,
              priority_default: str = "Medium", parent_id: str | None = None,
              on_created=None):
    if shipment_id and not exception_id:
        exc_ids = q("SELECT id, exc_type FROM exceptions WHERE status!='Resolved' AND shipment_id=? ORDER BY id DESC",
                    (shipment_id,))
    else:
        exc_ids = q("SELECT id, exc_type FROM exceptions WHERE status!='Resolved' ORDER BY id DESC")
    ships = q("SELECT id, customer FROM shipments ORDER BY id DESC")
    sched0 = scheduled_default or today()
    due0 = max(sched0, today()) + dt.timedelta(days=0 if scheduled_default else 2)
    who_opts = assignee_options(assignee_default)
    fs = Slots()
    with st.form(fk(form)):
        title = field(fs, "title", None, "text_input", "Título de la tarea", key=fk(form, "title"))
        desc = st.text_area("Descripción (opcional)", height=70, key=fk(form, "desc"))
        c1, c2 = st.columns(2)
        ttype = c1.selectbox("Tipo de ticket", TASK_TYPES, format_func=L, key=fk(form, "type"))
        assignee = c2.selectbox("Responsable", who_opts, format_func=L, key=fk(form, "who"),
                                index=who_opts.index(assignee_default) if assignee_default in who_opts else 0)
        prio = st.radio("Prioridad", TASK_PRIORITIES, index=TASK_PRIORITIES.index(priority_default),
                        format_func=lambda p: PRIORITY_ES[p], horizontal=True, key=fk(form, "prio"))
        mode = st.radio("Modo del ticket", TASK_MODES, format_func=L, horizontal=True, key=fk(form, "mode"),
                        help="Activo: requiere acción inmediata. Pasivo: bloqueado por otra área o dependencia.")
        blocked = field(fs, "blocked", None, "text_input", "Bloqueada por (obligatorio si el modo es Pasiva)",
                        key=fk(form, "blocked"))
        c3, c4, c5 = st.columns(3)
        scheduled = c3.date_input("Día de trabajo programado", value=sched0, key=fk(form, "sched"))
        due_d = c4.date_input("Fecha límite", value=due0, key=fk(form, "dued"))
        due_t = c5.time_input("Hora límite", value=dt.time(17, 0), key=fk(form, "duet"))
        fs.at("dates")
        if exception_id:
            exc_sel, ship_sel = exception_id, shipment_id
            st.markdown(f"**Excepción vinculada:** {esc(exception_id)}")
        else:
            if shipment_id:
                ship_sel = shipment_id
                st.markdown(f"**Envío vinculado:** {esc(shipment_id)}")
            else:
                ship_sel = st.selectbox("Envío relacionado (opcional)", [None] + list(ships.id),
                                        format_func=lambda x: "Ninguno" if x is None else x, key=fk(form, "ship"))
            exc_sel = field(fs, "link", None, "selectbox", "Excepción relacionada (opcional)",
                            [None] + list(exc_ids.id), format_func=lambda x: "Ninguna" if x is None else x,
                            key=fk(form, "exc"))
        ok = st.form_submit_button("Crear tarea", type="primary")
        fs.end()
    if ok and not fs.show(v_task(title, mode, blocked, scheduled, due_d, exc_sel, ship_sel)):
        with saving():
            tid = create_task(title, desc, ttype, mode, blocked, assignee, exc_sel, ship_sel, scheduled,
                              dt.datetime.combine(due_d, due_t), priority=prio,
                              parent_id=parent_id or "")
        flash(f"Tarea {tid} creada.")
        if parent_id:
            _tw_send(parent_id, "internal", f"Tarea {tid} creada desde este ticket.",
                     st.session_state.current_user, kind="system")
            _tw_audit("task", parent_id, "subtarea", "", tid, st.session_state.current_user)
        if on_created:
            on_created(tid)
        bump(form)
        st.session_state["_set_sel_task"] = tid
        st.rerun()


def open_dialog(title: str, body, *args, width="large"):
    st.dialog(title, width=width)(body)(*args)


def evento_body(sid: str):
    ship = one("SELECT * FROM shipments WHERE id=?", (sid,))
    ms = milestones().get(sid, {})
    form, fs = f"event_{sid}", Slots()
    with st.form(fk(form)):
        c1, c2 = st.columns(2)
        etype = field(fs, "etype", c1, "selectbox", "Tipo de evento", USER_EVENT_TYPES, format_func=L,
                      key=fk(form, "t"))
        edate = field(fs, "edate", c2, "date_input", "Fecha del evento", value=today(), key=fk(form, "d"))
        notes = st.text_input("Notas (opcional)", key=fk(form, "n"))
        ok = st.form_submit_button("Registrar evento", type="primary")
        fs.end()
    if ok and not fs.show(v_event(etype, edate, ms, parse_date(ship["order_date"]))):
        with saving():
            record_event(sid, etype, edate, notes, st.session_state.current_user)
        flash(f"Evento '{L(etype)}' registrado en {sid}.")
        bump(form)
        st.rerun()


def excepcion_envio_body(sid: str):
    exception_form(f"exc_{sid}", shipment_id=sid)


def excepcion_lote_body(bid: int):
    exception_form(f"excb_{bid}", batch_id=bid)


def tarea_envio_body(sid: str):
    task_form(f"task_ship_{sid}", shipment_id=sid)


def tarea_excepcion_body(eid: str):
    e = one("SELECT shipment_id FROM exceptions WHERE id=?", (eid,))
    task_form(f"task_exc_{eid}", exception_id=eid, shipment_id=e["shipment_id"] if e else None)


def tarea_dia_body(day_iso: str):
    day = dt.date.fromisoformat(day_iso)
    st.markdown(f"**{fdate_long(day)}**")
    existing = q("SELECT * FROM tasks WHERE scheduled_date=? ORDER BY due_at", (day_iso,))
    if existing.empty:
        st.markdown('<div class="muted">No hay tareas programadas para este día.</div>', unsafe_allow_html=True)
    else:
        with st.expander(f"Tareas ya programadas este día ({len(existing)})"):
            task_table(existing, None, None, True, int(get_setting("at_risk_days")))
    who = st.session_state.get("cal_who")
    task_form(f"cal_task_{day_iso}", scheduled_default=day,
              assignee_default=who if who not in (None, "All", UNASSIGNED) else None)


def resolver_body(eid: str):
    e = one("SELECT * FROM exceptions WHERE id=?", (eid,))
    st.markdown(f"**{esc(e['id'])}**: {esc(L(e['exc_type']))}")
    st.write(e["description"])
    form, fs = f"resolve_{eid}", Slots()
    with st.form(fk(form)):
        rnotes = field(fs, "rnotes", None, "text_area", "Notas de resolución (obligatorias)",
                       value=e["resolution_notes"] or "", key=fk(form, "n"),
                       placeholder="Qué se hizo para resolverla")
        ok = st.form_submit_button("Resolver excepción", type="primary")
        fs.end()
    errs = [] if rnotes.strip() else [("rnotes", "Escribe las notas de resolución para cerrar la excepción.")]
    if ok and not fs.show(errs):
        with saving():
            update_exception(eid, e["exc_type"], e["description"], "Resolved", e["assignee"],
                             parse_date(e["due_date"]), rnotes, st.session_state.current_user)
        flash(f"Excepción {eid} resuelta.")
        bump(form)
        st.rerun()


def confirmar_quitar_body(sid: str, rem_ids: list):
    labels = [r.batch_code for r in df_batches().itertuples() if r.id in rem_ids]
    st.markdown(f"Se quitarán **{len(rem_ids)} lote(s)** del envío **{esc(sid)}**: {esc(', '.join(labels))}.")
    st.markdown('<div class="muted">Los lotes quedarán disponibles para asignarlos a otro envío.</div>',
                unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        with st.container(key=f"danger_confirm_rm_{sid}"):
            confirm = st.button("Sí, quitar lotes", key=f"confirm_rm_{sid}")
    cancel = c2.button("Cancelar", key=f"cancel_rm_{sid}")
    if confirm:
        with saving():
            set_shipment_batches(sid, remove_ids=rem_ids)
        flash(f"{len(rem_ids)} lote(s) quitado(s) del envío {sid}.")
        st.rerun()
    if cancel:
        st.rerun()


def confirmar_quitar_ejemplo_body():
    st.markdown("Se eliminarán **todos los registros de ejemplo** y todo lo vinculado a ellos "
                "(eventos, excepciones, tareas y notas). Tus propios registros se conservan, "
                "salvo los que dependan de datos de ejemplo.")
    c1, c2 = st.columns(2)
    with c1:
        with st.container(key="danger_confirm_sample"):
            confirm = st.button("Sí, quitar datos de ejemplo", key="confirm_sample")
    cancel = c2.button("Cancelar", key="cancel_sample")
    if confirm:
        with saving():
            remove_sample_data()
        flash("Datos de ejemplo eliminados.")
        st.rerun()
    if cancel:
        st.rerun()

import textwrap

def page_notification_feed():
    page_header("Notifications", "Chronological activity feed (Oct 2026)")
    
    raw_data = textwrap.dedent("""\
        5 de octubre de 2026|Sample|S|registró «Pedido creado»|Envío SHP-1001 Pedido creado|Shipment registered|5 oct 2026|Evento
        7 de octubre de 2026|Sample|S|registró «Recogido»|Envío SHP-1001 Recogido||7 oct 2026|Evento
        8 de octubre de 2026|Sample|S|registró «Excepción registrada»|Envío SHP-1001 Excepción registrada|EXC-2005: Documentation missing|8 oct 2026|Evento
        8 de octubre de 2026|Marta Gómez|MG|registró una excepción|Excepción EXC-2005 Documentación faltante|Certificate of origin missing at booking.|8 oct 2026|Excepción
        9 de octubre de 2026|Sample|S|registró «En tránsito»|Envío SHP-1001 En tránsito||9 oct 2026|Evento
        10 de octubre de 2026|Sample|S|registró «Excepción resuelta»|Envío SHP-1001 Excepción resuelta|EXC-2005: Documentation missing|10 oct 2026|Evento
        10 de octubre de 2026|Marta Gómez|MG|resolvió la excepción|Excepción EXC-2005 Resuelta|Certificate issued and uploaded.|10 oct 2026|Excepción
        11 de octubre de 2026|Sample|S|registró «Pedido creado»|Envío SHP-1002 Pedido creado|Shipment registered|11 oct 2026|Evento
        14 de octubre de 2026|Sample|S|registró «Recogido»|Envío SHP-1002 Recogido||14 oct 2026|Evento
        16 de octubre de 2026|Sample|S|registró «En tránsito»|Envío SHP-1002 En tránsito||16 oct 2026|Evento
        17 de octubre de 2026|Sample|S|registró «Pedido creado»|Envío SHP-1003 Pedido creado|Shipment registered|17 oct 2026|Evento
        20 de octubre de 2026|Sample|S|registró «Recogido»|Envío SHP-1003 Recogido||20 oct 2026|Evento
        22 de octubre de 2026|Sample|S|registró «En tránsito»|Envío SHP-1003 En tránsito||22 oct 2026|Evento
        23 de octubre de 2026|Sample|S|registró «Pedido creado»|Envío SHP-1004 Pedido creado|Shipment registered|23 oct 2026|Evento
        23 de octubre de 2026|Sample|S|registró «Entregado»|Envío SHP-1001 Entregado||23 oct 2026|Evento
        23 de octubre de 2026|Marta Gómez|MG|asignó una tarea|Tarea TSK-3015 Hecha|Archive documents for SHP-1001|23 oct 2026|Tarea
        25 de octubre de 2026|Sample|S|registró «Excepción registrada»|Envío SHP-1002 Excepción registrada|EXC-2004: Carrier delay|25 oct 2026|Evento
        25 de octubre de 2026|Sample|S|registró «Recogido»|Envío SHP-1004 Recogido||25 oct 2026|Evento
        25 de octubre de 2026|Marta Gómez|MG|completó la tarea|Tarea TSK-3015 Hecha|Archive documents for SHP-1001|25 oct 2026|Tarea
        25 de octubre de 2026|Luis Pérez|LP|registró una excepción|Excepción EXC-2004 Retraso del transportista|Carrier missed the connection in Panama.|25 oct 2026|Excepción
        25 de octubre de 2026|Ana Rivera|AR|asignó una tarea|Tarea TSK-3009 Hecha|Send delay notice to Pacific Grocers|25 oct 2026|Tarea
        26 de octubre de 2026|Sample|S|registró «En tránsito»|Envío SHP-1004 En tránsito||26 oct 2026|Evento
        27 de octubre de 2026|Sample|S|registró «Pedido creado»|Envío SHP-1005 Pedido creado|Shipment registered|27 oct 2026|Evento
        28 de octubre de 2026|Ana Rivera|AR|completó la tarea|Tarea TSK-3009 Hecha|Send delay notice to Pacific Grocers|28 oct 2026|Tarea
        28 de octubre de 2026|Sample|S|registró «Excepción registrada»|Envío SHP-1003 Excepción registrada|EXC-2001: Customs hold|28 oct 2026|Evento
        28 de octubre de 2026|Marta Gómez|MG|asignó una tarea|Tarea TSK-3001 En curso|Chase customs release for SHP-1003|28 oct 2026|Tarea
        28 de octubre de 2026|Customs Team|CT|registró una excepción|Excepción EXC-2001 Retención aduanera|Cargo held at Hamburg port pending duty paperwork.|28 oct 2026|Excepción
        29 de octubre de 2026|Sample|S|registró «Excepción registrada»|Envío SHP-1003 Excepción registrada|EXC-2002: Quantity mismatch|29 oct 2026|Evento
        29 de octubre de 2026|Luis Pérez|LP|dejó una nota en|el equipo|Air cargo to Tokyo is tight this week, confirm slots two days ahead.|29 oct 2026|Nota
        29 de octubre de 2026|Ana Rivera|AR|registró una excepción|Excepción EXC-2002 Diferencia de cantidad|Port count shows 120 kg fewer than the packing list.|29 oct 2026|Excepción
        29 de octubre de 2026|Luis Pérez|LP|asignó una tarea|Tarea TSK-3010 Hecha|Final count reconciliation SHP-1002|29 oct 2026|Tarea
        29 de octubre de 2026|Ana Rivera|AR|asignó una tarea|Tarea TSK-3002 En curso|Recount batch LOT-AVO-2411-B at port|29 oct 2026|Tarea
        29 de octubre de 2026|Ana Rivera|AR|asignó una tarea|Tarea TSK-3003 Por hacer|Upload corrected packing list|29 oct 2026|Tarea
        29 de octubre de 2026|Ana Rivera|AR|asignó una tarea|Tarea TSK-3013 Por hacer|Reconcile pallet counts for SHP-1004|29 oct 2026|Tarea
        30 de octubre de 2026|Luis Pérez|LP|completó la tarea|Tarea TSK-3010 Hecha|Final count reconciliation SHP-1002|30 oct 2026|Tarea
        30 de octubre de 2026|Sample|S|registró «Excepción registrada»|Envío SHP-1005 Excepción registrada|EXC-2006: Documentation missing|30 oct 2026|Evento
        30 de octubre de 2026|Sample|S|registró «Entregado»|Envío SHP-1002 Entregado||30 oct 2026|Evento
        30 de octubre de 2026|Sample|S|registró «Pedido creado»|Envío SHP-1006 Pedido creado|Shipment registered|30 oct 2026|Evento
        30 de octubre de 2026|Sample|S|registró «Excepción registrada»|Envío SHP-1004 Excepción registrada|EXC-2003: Temperature deviation|30 oct 2026|Evento
        30 de octubre de 2026|Marta Gómez|MG|dejó una nota en|el equipo|ICA certificates now take 3 working days instead of 2.|30 oct 2026|Nota
        30 de octubre de 2026|Ana Rivera|AR|dejó una nota en|Envío SHP-1003|Broker expects release within 48h once duty paperwork is in.|30 oct 2026|Nota
        30 de octubre de 2026|Luis Pérez|LP|asignó una tarea|Tarea TSK-3004 Por hacer|Request temperature logger data from carrier|30 oct 2026|Tarea
        30 de octubre de 2026|Luis Pérez|LP|asignó una tarea|Tarea TSK-3005 Por hacer|Inspect cargo on arrival in Tokyo|30 oct 2026|Tarea
        30 de octubre de 2026|Marta Gómez|MG|asignó una tarea|Tarea TSK-3006 Por hacer|Collect missing phytosanitary certificate|30 oct 2026|Tarea
        30 de octubre de 2026|Ana Rivera|AR|asignó una tarea|Tarea TSK-3007 Por hacer|Confirm new pickup slot with carrier|30 oct 2026|Tarea
        30 de octubre de 2026|Quality Team|QT|asignó una tarea|Tarea TSK-3008 Por hacer|Quality sampling of LOT-AVO-2412-A|30 oct 2026|Tarea
        30 de octubre de 2026|Quality Team|QT|registró una excepción|Excepción EXC-2007 Problema de calidad|Skin blemishes found in routine sampling.|30 oct 2026|Excepción
        30 de octubre de 2026|Sistema|S|creó una tarea sin asignar|Tarea TSK-3011 Por hacer|Prepare export documents for SHP-1006|30 oct 2026|Tarea
        30 de octubre de 2026|Luis Pérez|LP|registró una excepción|Excepción EXC-2003 Desviación de temperatura|Logger shows 3 hours above the allowed range during airport transfer.|30 oct 2026|Excepción
        30 de octubre de 2026|Marta Gómez|MG|registró una excepción|Excepción EXC-2006 Documentación faltante|Phytosanitary certificate not yet issued.|30 oct 2026|Excepción
        30 de octubre de 2026|Customs Team|CT|asignó una tarea|Tarea TSK-3014 Por hacer|Customs broker pre-clearance for SHP-1006|30 oct 2026|Tarea
        30 de octubre de 2026|Sistema|S|creó una tarea sin asignar|Tarea TSK-3012 Por hacer|Schedule reefer pickup for SHP-1006|30 oct 2026|Tarea
        31 de octubre de 2026|Marta Gómez|MG|dejó una nota en|el equipo|Holaaa|31 oct 2026|Nota
        31 de octubre de 2026|Marta Gómez|MG|dejó una nota en|Excepción EXC-2002|Hj|31 oct 2026|Nota
        31 de octubre de 2026|Logistics Team|LT|asignó una tarea|Tarea TSK-3016 Por hacer|Hla|31 oct 2026|Tarea
        31 de octubre de 2026|Marta Gómez|MG|dejó una nota en|Lote 2|*Centralizar en Puerto|31 oct 2026|Nota
        31 de octubre de 2026|Luis Pérez|LP|dejó una nota en|Lote 12|Coraline did not complete Q1|31 oct 2026|Nota
        31 de octubre de 2026|Ana Rivera|AR|dejó una nota en|el equipo|Perra|31 oct 2026|Nota
        31 de octubre de 2026|Ana Rivera|AR|dejó una nota en|el equipo|Need to deploy bitch|31 oct 2026|Nota
        31 de octubre de 2026|Luis Pérez|LP|resolvió la excepción|Excepción EXC-2004 Resuelta|New ETA confirmed, customer informed and documents reissued.|31 oct 2026|Excepción
        31 de octubre de 2026|Sample|S|registró «Excepción resuelta»|Envío SHP-1002 Excepción resuelta|EXC-2004: Carrier delay|31 oct 2026|Evento
        31 de octubre de 2026|Marta Gómez|MG|registró «Entregado»|Envío SHP-1003 Entregado|11 Aguacates dañados|31 oct 2026|Evento
        31 de octubre de 2026|Marta Gómez|MG|registró «Excepción registrada»|Envío SHP-1003 Excepción registrada|EXC-2008: Carrier delay|31 oct 2026|Evento
        31 de octubre de 2026|Ana Rivera|AR|dejó una nota en|el equipo|Weekly exception review is on Thursday morning.|31 oct 2026|Nota
        31 de octubre de 2026|Luis Pérez|LP|dejó una nota en|Envío SHP-1004|Consignee asked for a temperature report with the delivery.|31 oct 2026|Nota
        31 de octubre de 2026|Logistics Team|LT|registró una excepción|Excepción EXC-2008 Retraso del transportista|Holassssssss|31 oct 2026|Excepción
    """).strip().split("\n")

    rows = []
    for line in raw_data:
        parts = line.split("|")
        if len(parts) == 8:
            rows.append({
                "date": parts[0],
                "actor": parts[1],
                "initials": parts[2],
                "action": parts[3],
                "subject": parts[4],
                "snippet": parts[5],
                "ts": parts[6],
                "tipo": parts[7]
            })
            
    df = pd.DataFrame(rows)

    # Render HTML feed
    html_rows = ['<div class="notif-list" style="max-height:none; overflow:visible;">']
    
    for day, group in df.groupby("date", sort=False):
        html_rows.append(f'<div class="notif-date">{esc(day)}</div>')
        for r in group.itertuples():
            unread = "unread" # Keep them visually highlighted
            
            # Determine avatar color based on type
            color_map = {"Evento": "#FDB022", "Excepción": "#F04438", "Tarea": "#5B4FE0", "Nota": "#12B76A"}
            avatar_bg = color_map.get(r.tipo, "#667085")
            
            tag_html = f'<span class="notif-tag">{esc(r.tipo)}</span>'
            dot_html = '<div class="notif-dot"></div>'
            
            html_rows.append(
                f'<div class="notif-row {unread}">'
                f'<div class="notif-accent"></div>'
                f'<div class="notif-avatar" style="background:{avatar_bg};">{esc(r.initials)}</div>'
                f'<div class="notif-content">'
                f'<div class="notif-line1"><span class="who">{esc(r.actor)}</span> {esc(r.action)}</div>'
                f'<div class="notif-line2">{esc(r.subject)} {tag_html}</div>'
                f'<div class="notif-line3">{esc(r.snippet)}</div>'
                f'<div class="notif-line4"><span>{esc(r.ts)}</span></div>'
                f'</div>{dot_html}</div>'
            )
    
    html_rows.append('</div>')
    
    # Wrap it in a nice container
    with st.container(border=True):
        st.markdown("".join(html_rows), unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Página: Centro de resolución (Dashboard)
# ---------------------------------------------------------------------------
def search_results(text: str):
    like = f"%{text.strip()}%"
    return (q("SELECT id, customer, destination FROM shipments WHERE id LIKE ? OR customer LIKE ? "
              "OR destination LIKE ? LIMIT 10", (like, like, like)),
            q("SELECT b.id, b.batch_code, p.name AS product, sb.shipment_id FROM batches b "
              "JOIN products p ON p.id=b.product_id LEFT JOIN shipment_batches sb ON sb.batch_id=b.id "
              "WHERE b.batch_code LIKE ? LIMIT 10", (like,)),
            q("SELECT id, exc_type, status FROM exceptions WHERE id LIKE ? LIMIT 10", (like,)))


def clear_search():
    st.session_state["hub_search"] = ""


def render_search_results(text: str):
    ships, bats, excs = search_results(text)
    with st.container(border=True):
        a, b = st.columns([4, 1.2], vertical_alignment="center")
        a.markdown(f"**Resultados de la búsqueda:** {esc(text)}")
        b.button("Limpiar búsqueda", key="hub_clear_search", on_click=clear_search)
        if ships.empty and bats.empty and excs.empty:
            st.markdown('<div class="muted">No hay envíos, lotes ni excepciones que coincidan. '
                        'Prueba con otro código o con parte del nombre del cliente.</div>', unsafe_allow_html=True)
        for r in ships.itertuples():
            x, y = st.columns([5, 1.4], vertical_alignment="center")
            x.markdown(f"{badge('ENVÍO', BLUE)} **{r.id}** {esc(r.customer)}, {esc(r.destination)}",
                       unsafe_allow_html=True)
            y.button("Abrir envío", key=f"s_ship_{r.id}", on_click=goto, args=("Shipments",),
                     kwargs={"sel_shipment": r.id, "ship_view": "detail"})
        for r in bats.itertuples():
            x, y = st.columns([5, 1.4], vertical_alignment="center")
            x.markdown(f"{badge('LOTE', PURPLE)} **{esc(r.batch_code)}** {esc(r.product)} "
                       f'<span class="muted">{esc(r.shipment_id or "sin enviar")}</span>', unsafe_allow_html=True)
            y.button("Abrir lote", key=f"s_bat_{r.id}", on_click=goto, args=("Batches & Products",),
                     kwargs={"sel_batch": int(r.id), "bat_view": "lookup"})
        for r in excs.itertuples():
            x, y = st.columns([5, 1.4], vertical_alignment="center")
            x.markdown(f"{badge('EXCEPCIÓN', RED)} **{r.id}** {esc(L(r.exc_type))} "
                       f"{status_badge(L(r.status))}", unsafe_allow_html=True)
            y.button("Abrir excepción", key=f"s_exc_{r.id}", on_click=goto, args=("Exceptions",),
                     kwargs={"sel_exception": r.id, "exc_view": "detail"})


def _trend(series: pd.Series, last_n: int = 7) -> float | None:
    """Variación % simple entre los dos últimos bloques de last_n días, para el micro-trend del KPI."""
    if len(series) < last_n * 2:
        return None
    recent = series.tail(last_n).sum()
    prev = series.tail(last_n * 2).head(last_n).sum()
    if prev == 0:
        return None
    return (recent - prev) / prev * 100


def page_hub():
    # ---- Header: título + búsqueda global + acción Export CSV -----------------
    user, t = st.session_state.current_user, today()
    window = int(get_setting("at_risk_days"))

    head_l, head_r = st.columns([3, 2], vertical_alignment="center")
    with head_l:
        st.markdown('<div class="page-title">Dashboard</div>', unsafe_allow_html=True)
    with head_r:
        b0, b1, b2 = st.columns([0.5, 2.0, 1.2], vertical_alignment="center")
        with b0.popover("⋯", key="hub_more"):
            st.button("Ver envíos", key="hub_all_ships", use_container_width=True,
                      on_click=goto, args=("Shipments",), kwargs={"ship_view": "all"})
            st.button("Nueva excepción", key="hub_new_exc", use_container_width=True,
                      on_click=goto, args=("Exceptions",), kwargs={"exc_view": "new"})
        b1.text_input("Búsqueda global", key="hub_search",
                      placeholder="Buscar envío, lote o excepción…",
                      label_visibility="collapsed", on_change=goto,
                      args=("Resolution Hub",))
        # Export CSV real del estado actual (envíos + excepciones + tareas)
        if b2.button("Export CSV", key="hub_export", type="primary", use_container_width=True):
            st.session_state["_hub_export_ready"] = True
    if st.session_state.get("_hub_export_ready"):
        sh_exp = df_shipments()
        exc_exp = df_exceptions()
        export_df = sh_exp[["id", "customer", "destination", "status", "planned_delivery",
                            "overall_delay", "open_exc", "quantity"]].copy()
        b1, b2 = st.columns([3, 1.4], vertical_alignment="center")
        b1.download_button(
            "Descargar export de envíos (CSV)",
            export_df.to_csv(index=False).encode("utf-8"),
            file_name=f"trazadata_envios_{t.isoformat()}.csv", mime="text/csv",
            key="hub_export_dl")
        if b2.button("Cerrar", key="hub_export_close"):
            st.session_state.pop("_hub_export_ready", None)
            st.rerun()

    # ---- Datos base ----------------------------------------------------------
    exc = df_exceptions()
    tasks = q("SELECT * FROM tasks")
    sh = df_shipments()
    open_exc = exc[exc.status != "Resolved"]
    resolved_today = exc[exc.resolved_at.fillna("").str[:10] == t.isoformat()]

    # Micro-trends (comparación simple por bloques de 7 días sobre fechas reales)
    exc_by_day = (exc.assign(d=exc.created_date)
                    .groupby("d").size().sort_index())
    ship_by_day = (sh.assign(d=sh.order_date)
                     .groupby("d").size().sort_index())
    open_by_day = (open_exc.assign(d=open_exc.created_date)
                            .groupby("d").size().sort_index())

    # ---- KPIs operativos -----------------------------------------------------
    activos = sh[sh.status != "Delivered"]
    en_transito = sh[sh.status.isin(["Picked Up", "In Transit"])]
    llegan = activos[(activos.planned_delivery >= t.isoformat()) &
                     (activos.planned_delivery <= (t + dt.timedelta(days=7)).isoformat())]
    en_riesgo = activos[(activos.overall_delay >= 1) | (activos.open_exc > 0)]
    entregados = sh[sh.status == "Delivered"]
    a_tiempo = entregados[entregados.overall_delay <= 0]
    otif = (len(a_tiempo) / len(entregados) * 100) if len(entregados) else 0.0

    c = st.columns(4)
    kpi_trend_card(c[0], "En tránsito", fnum(len(en_transito)), None,
                   compare_text="Recogidos, aún sin entregar")
    kpi_trend_card(c[1], "Llegan ≤ 7 días", fnum(len(llegan)), None,
                   compare_text="Entrega planificada esta semana")
    kpi_trend_card(c[2], "En riesgo", fnum(len(en_riesgo)), None,
                   compare_text="Con retraso o excepción abierta")
    kpi_trend_card(c[3], "Cumplimiento", f"{otif:.0f}%", None,
                   compare_text=f"{len(a_tiempo)} de {len(entregados)} entregas a tiempo")

    # ---- Fila 2: llegadas (gantt) + excepciones por tipo --------------------
    left, right = st.columns([1.55, 1])
    with left:
        with st.container(border=True):
            st.markdown(
                '<div class="dash-card-title">Llegadas y riesgo</div>'
                '<div class="lg-inline">'
                f'<span><i style="background:{LIGHT["blue"]}"></i>En curso</span>'
                f'<span><i style="background:{LIGHT["red"]}"></i>En riesgo</span>'
                f'<span><i style="background:{LIGHT["green"]}"></i>Entregado</span>'
                '</div>', unsafe_allow_html=True)
            g_rows = []
            for r in sh.to_dict("records"):
                fin = parse_date(r["planned_delivery"])
                if r["status"] == "Delivered":
                    riesgo = "Entregado"
                elif r["overall_delay"] > 0 or r["open_exc"] > 0:
                    riesgo = "En riesgo"
                else:
                    riesgo = "En curso"
                g_rows.append({
                    "Envío": r["id"],
                    "Inicio": pd.Timestamp(parse_date(r["planned_pickup"])),
                    "Fin": pd.Timestamp(fin),
                    "Riesgo": riesgo,
                    "Cliente": r["customer"],
                    "Retraso": int(r["overall_delay"]),
                })
            if not g_rows:
                st.markdown('<div class="muted">Sin envíos en la ventana.</div>',
                            unsafe_allow_html=True)
            else:
                gdf = pd.DataFrame(g_rows).sort_values("Fin").tail(8)
                orden = gdf["Envío"].tolist()
                gantt = (alt.Chart(gdf)
                         .mark_bar(cornerRadius=3, size=11)
                         .encode(
                             y=alt.Y("Envío:N", sort=orden, title=None,
                                     axis=alt.Axis(labelFontSize=9, tickSize=0,
                                                   domain=False, labelOverlap=False)),
                             x=alt.X("Inicio:T", title=None,
                                     axis=alt.Axis(format="%d %b", labelFontSize=9, grid=False)),
                             x2="Fin:T",
                             color=alt.Color(
                                 "Riesgo:N",
                                 scale=alt.Scale(domain=["En curso", "En riesgo", "Entregado"],
                                                 range=[LIGHT["blue"], LIGHT["red"], LIGHT["green"]]),
                                 legend=None),
                             tooltip=["Envío:N", "Cliente:N", "Riesgo:N", "Retraso:Q"],
                         )
                         .properties(height=max(140, 30 * len(gdf))))
                show_chart(gantt)

    with right:
        with st.container(border=True):
            st.markdown('<div class="dash-card-title">Excepciones por tipo</div>',
                        unsafe_allow_html=True)
            if exc.empty:
                st.markdown('<div class="muted">Sin datos todavía.</div>', unsafe_allow_html=True)
            else:
                by_type = exc.groupby("exc_type").size().sort_values(ascending=False).reset_index(name="n")
                by_type["exc_type"] = by_type["exc_type"].map(L)
                total = int(by_type["n"].sum())
                paleta = [LIGHT["blue"], LIGHT["purple"], LIGHT["green"], LIGHT["red"],
                          LIGHT["yellow"], LIGHT["gray"]]
                dominio = by_type["exc_type"].tolist()
                d1, d2 = st.columns([1, 1.05])
                with d1:
                    donut = (alt.Chart(by_type)
                             .mark_arc(innerRadius=0, outerRadius=74, cornerRadius=2)
                             .encode(theta="n:Q",
                                     color=alt.Color("exc_type:N", legend=None,
                                                     scale=alt.Scale(domain=dominio,
                                                                     range=paleta[:len(dominio)])),
                                     tooltip=["exc_type:N", "n:Q"])
                             .properties(height=170))
                    show_chart(donut)
                with d2:
                    rows = "".join(
                        f'<div class="lg-row"><span class="lg-dot" style="background:{c}"></span>'
                        f'<span class="lg-name">{esc(r.exc_type)}</span>'
                        f'<b>{r.n / total * 100:.0f}%</b></div>'
                        for r, c in zip(by_type.itertuples(), paleta))
                    st.markdown(f'<div class="lg-list">{rows}</div>', unsafe_allow_html=True)

    # ---- Fila 3: retraso por etapa + bandeja de hoy -------------------------
    left2, right2 = st.columns([1.55, 1])
    with left2:
        with st.container(border=True):
            st.markdown('<div class="dash-card-title">Retraso por etapa</div>',
                        unsafe_allow_html=True)
            ms_all = milestones()
            st_rows = []
            for r in sh.to_dict("records"):
                st_rows += stage_rows(r, ms_all.get(r["id"], {}))
            disp = pd.DataFrame(st_rows)
            if disp.empty:
                st.markdown('<div class="muted">Sin etapas calculadas.</div>', unsafe_allow_html=True)
            else:
                disp["Etapa"] = disp["Stage"].map(L)
                etapas = [L(x) for x in ["Picked Up", "In Transit", "Delivered"]]
                barras = (alt.Chart(disp)
                          .mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3)
                          .encode(
                              x=alt.X("Shipment:N", title=None,
                                      axis=alt.Axis(labelAngle=0, labelFontSize=9, grid=False)),
                              xOffset="Etapa:N",
                              y=alt.Y("Delay (days):Q", title="Días",
                                      axis=alt.Axis(labelFontSize=9, titleFontSize=9)),
                              color=alt.Color("Etapa:N", sort=etapas,
                                              scale=alt.Scale(domain=etapas,
                                                              range=[LIGHT["blue"], LIGHT["indigo"],
                                                                     LIGHT["green"]]),
                                              legend=alt.Legend(orient="bottom", title=None,
                                                                labelFontSize=10, symbolSize=60)),
                              tooltip=["Shipment:N", "Etapa:N", "Delay (days):Q"],
                          )
                          .properties(height=165))
                show_chart(barras)

    with right2:
        with st.container(border=True):
            st.markdown('<div class="dash-card-title">Bandeja de hoy</div>',
                        unsafe_allow_html=True)
            vencidas = exc[(exc.status != "Resolved") & (exc.due_date < t.isoformat())]
            tareas_v = tasks[(tasks.status != "Done") &
                             (tasks.due_at < now().strftime("%Y-%m-%d %H:%M"))]
            pend = []
            for r in vencidas.itertuples():
                pend.append(((t - parse_date(r.due_date)).days, "Excepción",
                             f"{r.id} · {L(r.exc_type)}", L(r.assignee or UNASSIGNED)))
            for r in tareas_v.itertuples():
                pend.append(((now() - parse_dt(r.due_at)).days, "Tarea",
                             f"{r.id} · {r.title}", L(r.assignee or UNASSIGNED)))
            pend.sort(key=lambda x: -x[0])
            if not pend:
                st.markdown('<div class="wk-empty">Sin excepciones ni tareas vencidas. '
                            'Todo al día.</div>', unsafe_allow_html=True)
            else:
                filas = "".join(
                    f'<div class="wk-row"><span class="wk-days">{d} d</span>'
                    f'<span class="wk-kind">{k}</span>'
                    f'<span class="wk-title" title="{esc(tit)}">{esc(tit)}</span>'
                    f'<span class="wk-who">{esc(who)}</span></div>'
                    for d, k, tit, who in pend[:5])
                st.markdown(f'<div class="wk-table">{filas}</div>', unsafe_allow_html=True)
                st.markdown(f'<div class="wk-foot">{len(pend)} pendiente(s) vencido(s)</div>',
                            unsafe_allow_html=True)

    # ---- Búsqueda activa (resultados) ---------------------------------------
    text = st.session_state.get("hub_search", "")
    if text.strip():
        render_search_results(text)


# ---------------------------------------------------------------------------
# Página: Envíos (Customer)
# ---------------------------------------------------------------------------
def page_shipments():
    page_header("Customer", "Envíos y clientes en tránsito")
    sh = df_shipments()
    view = view_switch("ship_view", {"detail": "Detalle del envío", "all": "Todos los envíos", "new": "Nuevo envío"})

    if view == "all":
        st.session_state.setdefault("ship_filter_status", list(MILESTONES))
        c1, c2 = st.columns([2, 2])
        text = c1.text_input("Filtrar por ID, cliente o destino", key="ship_filter_text")
        statuses = c2.multiselect("Estado", MILESTONES, format_func=L, key="ship_filter_status")
        adv = st.checkbox("Mostrar columnas avanzadas (transportista, lotes, cantidad)", key="ship_adv_cols")
        f = sh[sh.status.isin(statuses)]
        if text.strip():
            m = text.strip().lower()
            f = f[f.id.str.lower().str.contains(m) | f.customer.str.lower().str.contains(m)
                  | f.destination.str.lower().str.contains(m)]
        if f.empty:
            empty_state("No hay envíos con estos filtros.", "Ajusta el texto o los estados seleccionados, o crea un envío.",
                        ("ship_empty_new", "Crear envío", goto, ("Shipments",), {"ship_view": "new"}))
        else:
            data = {"Envío": f.id, "Cliente": f.customer, "Destino": f.destination,
                    "Estado": f.status.map(L), "Entrega planificada": f.planned_delivery.map(fdate),
                    "Retraso (días)": f.overall_delay, "Excepciones abiertas": f.open_exc}
            if adv:
                data.update({"Transportista": f.carrier, "Lotes": f.n_batches, "Cantidad": f.quantity})
            data["Origen"] = f.is_sample.map({1: "Ejemplo", 0: "Usuario"})
            view_df = pd.DataFrame(data)
            st.markdown('<div class="muted">Toca una fila para abrir el detalle del envío.</div>', unsafe_allow_html=True)
            try:
                ev = st.dataframe(view_df, width="stretch", hide_index=True, on_select="rerun",
                                  selection_mode="single-row", key="ship_table")
                rows = ev.selection.rows
                if rows:
                    st.session_state["_set_sel_shipment"] = view_df.iloc[rows[0]]["Envío"]
                    st.session_state["_set_ship_view"] = "detail"
                    st.rerun()
            except TypeError:
                show_df(view_df)
    elif view == "new":
        form_nuevo_envio()
    else:
        if sh.empty:
            empty_state("Aún no hay envíos.", "Crea el primer envío seleccionando los lotes que lo componen.",
                        ("ship_first", "Crear envío", goto, ("Shipments",), {"ship_view": "new"}))
        else:
            shipment_detail(sh)


def form_nuevo_envio():
    st.markdown('<div class="muted">Las fechas planificadas alimentan la analítica de planificado vs real. '
                'El evento "Pedido creado" se registra automáticamente.</div>', unsafe_allow_html=True)
    free = df_batches()
    free = free[free.shipment_id.isna()]
    free_label = {r.id: f"{r.batch_code} | {r.product} | {fnum(r.quantity)} {r.unit}" for r in free.itertuples()}
    f, fs = "new_shipment", Slots()
    with st.container(border=True):
        with st.form(fk(f)):
            c1, c2 = st.columns(2)
            customer = field(fs, "customer", c1, "text_input", "Cliente", key=fk(f, "cust"))
            dest = field(fs, "dest", c2, "text_input", "Destino", key=fk(f, "dest"))
            carrier = st.text_input("Transportista (opcional)", key=fk(f, "carrier"))
            c4, c5 = st.columns(2)
            order = field(fs, "order", c4, "date_input", "Fecha del pedido", value=today(), key=fk(f, "order"))
            p_pick = c5.date_input("Recogida planificada", value=today() + dt.timedelta(days=2), key=fk(f, "pick"))
            c6, c7 = st.columns(2)
            p_trans = c6.date_input("Tránsito planificado", value=today() + dt.timedelta(days=3), key=fk(f, "trans"))
            p_del = c7.date_input("Entrega planificada", value=today() + dt.timedelta(days=14), key=fk(f, "del"))
            fs.at("dates")
            chosen = field(fs, "batches", None, "multiselect", "Lotes que incluye (solo lotes aún sin enviar)",
                           list(free.id), format_func=free_label.get, key=fk(f, "batches"))
            ok = st.form_submit_button("Crear envío", type="primary")
            fs.end()
    if ok:
        errs = v_shipment(customer, dest, order, p_pick, p_trans, p_del)
        if not chosen:
            errs.append(("batches", "Selecciona al menos un lote para el envío."))
        if not fs.show(errs):
            with saving():
                sid = create_shipment(customer, dest, carrier, order, p_pick, p_trans, p_del, chosen,
                                      st.session_state.current_user)
            flash(f"Envío {sid} creado con {len(chosen)} lote(s).")
            bump(f)
            st.session_state["_set_sel_shipment"] = sid
            st.session_state["_set_ship_view"] = "detail"
            st.rerun()


def shipment_detail(sh: pd.DataFrame):
    labels = {r.id: f"{r.id} | {r.customer} a {r.destination}" for r in sh.itertuples()}
    sid = pick("sel_shipment", list(sh.id), "Seleccionar envío", labels.get)
    ship = sh[sh.id == sid].iloc[0].to_dict()
    ms = milestones().get(sid, {})
    status = ship["status"]
    delivered = status == "Delivered"
    stages = stage_rows(ship, ms)
    od, basis = overall_delay(stages)
    window = int(get_setting("at_risk_days"))

    with st.container(border=True):
        a, b = st.columns([2.4, 2.6], vertical_alignment="center")
        a.markdown(f"### {sid} {status_badge(L(status))} {src_badge(ship['is_sample'])}",
                   unsafe_allow_html=True)
        with b:
            x, y, z = st.columns(3)
            if x.button("Registrar evento", key=f"btn_ev_{sid}", type="primary"):
                open_dialog(f"Registrar evento en {sid}", evento_body, sid, width="small")
            if y.button("Registrar excepción", key=f"btn_exc_{sid}"):
                open_dialog(f"Registrar excepción para {sid}", excepcion_envio_body, sid)
            if z.button("Crear tarea", key=f"btn_task_{sid}"):
                open_dialog(f"Crear tarea para {sid}", tarea_envio_body, sid)
        c = st.columns(4)
        c[0].metric("Cliente", ship["customer"])
        c[1].metric("Destino", ship["destination"])
        c[2].metric("Cantidad", ship["quantity"])
        c[3].metric("Retraso global", f"{od} días", help=f"Base del cálculo: {basis}")
        if ship["carrier"]:
            st.markdown(f'<div class="muted">Transportista: {esc(ship["carrier"])}</div>', unsafe_allow_html=True)
        st.markdown(timeline_html(sid), unsafe_allow_html=True)

    st.subheader("Lotes y productos")
    bd = df_batches()
    bd = bd[bd.shipment_id == sid]
    show_df(pd.DataFrame({"Lote": bd.batch_code, "Producto": bd["product"],
                          "Cantidad": [f"{fnum(r.quantity)} {r.unit}" for r in bd.itertuples()],
                          "Producción": bd.production_date.map(fdate)}))
    st.markdown(f'<div class="muted">Total: {esc(ship["quantity"])} en {len(bd)} lote(s). '
                f'Los totales se calculan automáticamente.</div>', unsafe_allow_html=True)
    c1, c2, c3 = st.columns([2.2, 1.2, 1.6], vertical_alignment="bottom")
    lab_b = {int(r.id): r.batch_code for r in bd.itertuples()}
    go_b = c1.selectbox("Ir a un lote de este envío", list(lab_b), format_func=lab_b.get, key=f"go_batch_{sid}")
    c2.button("Abrir lote", key=f"go_batch_btn_{sid}", on_click=goto, args=("Batches & Products",),
              kwargs={"sel_batch": go_b, "bat_view": "lookup"})
    c3.download_button("Descargar lotes (CSV)", bd[["batch_code", "product", "sku", "quantity", "unit",
                                                    "production_date"]].to_csv(index=False).encode("utf-8"),
                       file_name=f"{sid}_lotes.csv", mime="text/csv", key=f"dl_{sid}")

    with st.expander("Gestionar lotes del envío"):
        if delivered:
            st.info("Los envíos entregados están bloqueados: no se pueden agregar ni quitar lotes.")
        else:
            allb = df_batches()
            free = allb[allb.shipment_id.isna()]
            lab = {r.id: f"{r.batch_code} | {r.product} | {fnum(r.quantity)} {r.unit}" for r in allb.itertuples()}
            fs = Slots()
            with st.form(f"batches_add_{sid}"):
                add_ids = field(fs, "add", None, "multiselect", "Lotes disponibles (aún sin enviar)",
                                list(free.id), format_func=lab.get)
                ok = st.form_submit_button("Agregar lotes al envío", type="primary")
                fs.end()
            if ok and not fs.show([] if add_ids else [("add", "Selecciona al menos un lote para agregar.")]):
                with saving():
                    set_shipment_batches(sid, add_ids=add_ids)
                flash(f"{len(add_ids)} lote(s) agregado(s) al envío {sid}.")
                st.rerun()
            st.divider()
            rem_ids = st.multiselect("Lotes a quitar del envío", list(bd.id), format_func=lab.get,
                                     key=f"rem_ids_{sid}")
            slot = st.empty()
            with st.container(key=f"danger_rm_{sid}"):
                rm = st.button("Quitar lotes seleccionados", key=f"btn_rm_{sid}")
            if rm:
                if not rem_ids:
                    slot.error("Selecciona al menos un lote para quitar.", icon="⚠️")
                elif len(bd) - len(rem_ids) < 1:
                    slot.error("Un envío debe conservar al menos un lote.", icon="⚠️")
                else:
                    open_dialog("Confirmar: quitar lotes", confirmar_quitar_body, sid, list(rem_ids), width="small")

    exc = df_exceptions()
    exc_s = exc[exc.shipment_id == sid]
    with st.expander(f"Excepciones asociadas ({len(exc_s)})", expanded=not exc_s.empty):
        exception_list(exc_s, f"sd_exc_{sid}", empty=(
            "Este envío no tiene excepciones.", "Si ocurre un problema, regístralo con el botón Registrar excepción.",
            None))
    tasks_s = q("SELECT * FROM tasks WHERE shipment_id=? ORDER BY due_at", (sid,))
    with st.expander(f"Tareas del envío ({len(tasks_s)})"):
        if tasks_s.empty:
            empty_state("Este envío no tiene tareas.", "Crea una tarea con el botón Crear tarea.", None)
        else:
            task_table(tasks_s, None, None, True, window)
    with st.expander("Planificado vs real"):
        show_df(pd.DataFrame({"Etapa": [L(r["Stage"]) for r in stages],
                              "Planificado": [fdate(r["Planned"]) for r in stages],
                              "Real": [fdate(r["Actual"]) for r in stages],
                              "Retraso (días)": [r["Delay (days)"] for r in stages],
                              "Base": [r["Basis"] for r in stages]}))
    ev = q("SELECT event_date, event_type, notes, created_by, is_sample FROM events WHERE shipment_id=? "
           "ORDER BY event_date, id", (sid,))
    with st.expander(f"Eventos registrados ({len(ev)})"):
        show_df(pd.DataFrame({"Fecha": ev.event_date.map(fdate), "Evento": ev.event_type.map(L), "Notas": ev.notes,
                              "Por": ev.created_by, "Origen": ev.is_sample.map({1: "Ejemplo", 0: "Usuario"})}))
    with st.expander("Notas operativas"):
        notes_panel("shipment", sid, f"note_{sid}")

    with st.expander("Editar datos del envío"):
        fs = Slots()
        with st.form(f"edit_ship_{sid}"):
            c1, c2 = st.columns(2)
            customer = field(fs, "customer", c1, "text_input", "Cliente", value=ship["customer"])
            dest = field(fs, "dest", c2, "text_input", "Destino", value=ship["destination"])
            carrier = st.text_input("Transportista", value=ship["carrier"] or "")
            c4, c5 = st.columns(2)
            p_pick = c4.date_input("Recogida planificada", value=parse_date(ship["planned_pickup"]))
            p_trans = c5.date_input("Tránsito planificado", value=parse_date(ship["planned_transit"]))
            p_del = st.date_input("Entrega planificada", value=parse_date(ship["planned_delivery"]))
            fs.at("dates")
            ok = st.form_submit_button("Guardar cambios del envío", type="primary")
            fs.end()
        if ok and not fs.show(v_shipment(customer, dest, parse_date(ship["order_date"]), p_pick, p_trans, p_del)):
            with saving():
                update_shipment(sid, customer, dest, carrier, p_pick, p_trans, p_del)
            flash(f"Envío {sid} actualizado.")
            st.rerun()


# ---------------------------------------------------------------------------
# Página: Lotes y productos (sub-sección de Customer)
# ---------------------------------------------------------------------------
def page_batches():
    page_header("Lotes y productos", "Trazabilidad por lote")
    bd = df_batches()
    view = view_switch("bat_view", {"lookup": "Consulta de lotes", "register": "Registrar lote",
                                    "products": "Productos"})

    if view == "lookup":
        text = st.text_input("Filtrar lotes por código, producto o envío", key="batch_filter")
        f = bd
        if text.strip():
            m = text.strip().lower()
            f = bd[bd.batch_code.str.lower().str.contains(m) | bd["product"].str.lower().str.contains(m)
                   | bd.shipment_id.fillna("").str.lower().str.contains(m)]
        if f.empty:
            empty_state("No hay lotes que coincidan.", "Cambia el filtro o registra un lote nuevo.",
                        ("bat_empty_new", "Registrar lote", goto, ("Batches & Products",), {"bat_view": "register"}))
            return
        show_df(pd.DataFrame({"Lote": f.batch_code, "Producto": f["product"],
                              "Cantidad": [f"{fnum(r.quantity)} {r.unit}" for r in f.itertuples()],
                              "Envío": f.shipment_id.fillna("Sin enviar"),
                              "Origen": f.is_sample.map({1: "Ejemplo", 0: "Usuario"})}))
        lab = {int(r.id): f"{r.batch_code} | {r.product}" for r in f.itertuples()}
        bid = pick("sel_batch", [int(i) for i in f.id], "Seleccionar lote para ver el detalle", lab.get)
        b = bd[bd.id == bid].iloc[0]
        with st.container(border=True):
            a, act = st.columns([2.2, 2.8], vertical_alignment="center")
            a.markdown(f"### {esc(b.batch_code)} {src_badge(b.is_sample)}", unsafe_allow_html=True)
            with act:
                x, y = st.columns(2)
                if x.button("Registrar excepción", key=f"btn_excb_{bid}", type="primary"):
                    open_dialog(f"Registrar excepción para {b.batch_code}", excepcion_lote_body, int(bid))
                if b.shipment_id:
                    y.button(f"Abrir envío {b.shipment_id}", key="batch_open_ship", on_click=goto,
                             args=("Shipments",), kwargs={"sel_shipment": b.shipment_id, "ship_view": "detail"})
                else:
                    y.button("Crear envío con este lote", key=f"batch_new_ship_{bid}", on_click=goto,
                             args=("Shipments",), kwargs={"ship_view": "new",
                                                          fk("new_shipment", "batches"): [int(bid)]})
            c = st.columns(4)
            c[0].metric("Producto", b["product"])
            c[1].metric("SKU", b.sku)
            c[2].metric("Cantidad", f"{fnum(b.quantity)} {b.unit}")
            c[3].metric("Producción", fdate(b.production_date))
            if not b.shipment_id:
                st.markdown('<div class="muted">Este lote aún no está asignado a un envío.</div>', unsafe_allow_html=True)
        exc = df_exceptions()
        exc_b = exc[exc.batch_id == bid]
        with st.expander(f"Excepciones del lote ({len(exc_b)})", expanded=not exc_b.empty):
            exception_list(exc_b, f"bl_exc_{bid}", empty=("Este lote no tiene excepciones.",
                                                          "Regístrala con el botón Registrar excepción.", None))
        with st.expander("Notas"):
            notes_panel("batch", bid, f"batch_note_{bid}")

    elif view == "register":
        prods = q("SELECT * FROM products ORDER BY name")
        plabel = {r.id: f"{r.name} ({r.sku}, {r.unit})" for r in prods.itertuples()}
        if prods.empty:
            empty_state("Primero registra un producto.", "Cada lote necesita un producto.",
                        ("bat_need_prod", "Registrar producto", goto, ("Batches & Products",), {"bat_view": "products"}))
            return
        f, fs = "new_batch", Slots()
        with st.container(border=True):
            with st.form(fk(f)):
                c1, c2 = st.columns(2)
                product_id = field(fs, "product", c1, "selectbox", "Producto", list(prods.id),
                                   format_func=plabel.get, key=fk(f, "prod"))
                code = field(fs, "code", c2, "text_input", "Código del lote (déjalo vacío para generarlo)",
                             key=fk(f, "code"))
                c3, c4 = st.columns(2)
                qty = field(fs, "qty", c3, "number_input", "Cantidad", min_value=0.0, step=100.0, key=fk(f, "qty"))
                pdate = field(fs, "pdate", c4, "date_input", "Fecha de producción", value=today(), key=fk(f, "pdate"))
                notes = st.text_input("Notas (opcional)", key=fk(f, "notes"))
                ok = st.form_submit_button("Registrar lote", type="primary")
                fs.end()
        if ok and not fs.show(v_batch(code, product_id, qty, pdate)):
            with saving():
                new_id = create_batch(code, product_id, qty, pdate, notes)
            flash("Lote registrado.")
            bump(f)
            st.session_state["_set_sel_batch"] = int(new_id)
            st.session_state["_set_bat_view"] = "lookup"
            st.rerun()

    else:
        prods = q("SELECT * FROM products ORDER BY name")
        if prods.empty:
            empty_state("Aún no hay productos.", "Registra el primero con el formulario de abajo.", None)
        else:
            show_df(pd.DataFrame({"SKU": prods.sku, "Producto": prods.name, "Categoría": prods.category,
                                  "Unidad": prods.unit,
                                  "Origen": prods.is_sample.map({1: "Ejemplo", 0: "Usuario"})}))
        f, fs = "new_product", Slots()
        with st.expander("Registrar producto", expanded=prods.empty):
            with st.form(fk(f)):
                c1, c2 = st.columns(2)
                sku = field(fs, "sku", c1, "text_input", "SKU", key=fk(f, "sku"))
                name = field(fs, "name", c2, "text_input", "Nombre del producto", key=fk(f, "name"))
                c3, c4 = st.columns(2)
                cat = c3.text_input("Categoría", key=fk(f, "cat"))
                unit = c4.selectbox("Unidad", ["kg", "unidades", "tallos", "cajas", "litros"], key=fk(f, "unit"))
                ok = st.form_submit_button("Registrar producto", type="primary")
                fs.end()
        if ok and not fs.show(v_product(sku, name)):
            with saving():
                create_product(sku, name, cat, unit)
            flash("Producto registrado.")
            bump(f)
            st.rerun()


# ---------------------------------------------------------------------------
# Página: Excepciones (Ticket)
# ---------------------------------------------------------------------------
def page_exceptions():
    page_header("Ticket", "Gestión de excepciones e incidencias")
    exc = df_exceptions()
    window = int(get_setting("at_risk_days"))
    view = view_switch("exc_view", {"detail": "Detalle de la excepción", "all": "Todas las excepciones",
                                    "new": "Nueva excepción"})

    if view == "new":
        with st.container(border=True):
            exception_form("new_exception")
        return
    if view == "all":
        st.session_state.setdefault("exc_f_status", ["Open", "In Progress"])
        st.session_state.setdefault("exc_f_who", "All")
        c1, c2 = st.columns(2)
        sts = c1.multiselect("Estado", EXC_STATUSES, format_func=L, key="exc_f_status")
        who = c2.selectbox("Responsable", ["All"] + assignee_options(), format_func=L, key="exc_f_who")
        c3, c4 = st.columns(2)
        types = c3.multiselect("Tipo", EXC_TYPES, format_func=L, key="exc_f_type")
        risk = c4.checkbox(f"Solo en riesgo (vencidas o con vencimiento en {window} días)", key="exc_f_risk")
        f = exc[exc.status.isin(sts)]
        if who != "All":
            f = f[f.assignee == who]
        if types:
            f = f[f.exc_type.isin(types)]
        if risk:
            f = f[(f.status != "Resolved") & (f.due_date <= (today() + dt.timedelta(days=window)).isoformat())]
        st.markdown(f'<div class="muted">{len(f)} excepción(es) mostrada(s).</div>', unsafe_allow_html=True)
        exception_list(f, "all_exc", empty=(
            "No hay excepciones con estos filtros.",
            "Ajusta los filtros o registra una nueva excepción.",
            ("exc_empty_new", "Registrar excepción", goto, ("Exceptions",), {"exc_view": "new"})))
        return

    if exc.empty:
        empty_state("Aún no hay excepciones registradas.", "Cuando ocurra un problema, regístralo aquí.",
                    ("exc_first", "Registrar excepción", goto, ("Exceptions",), {"exc_view": "new"}))
        return
    lab = {r.id: f"{r.id} | {L(r.exc_type)} | {L(r.status)}" for r in exc.itertuples()}
    eid = pick("sel_exception", list(exc.id), "Seleccionar excepción", lab.get)
    e = exc[exc.id == eid].iloc[0].to_dict()
    with st.container(border=True):
        a, act = st.columns([2.4, 2.6], vertical_alignment="center")
        a.markdown(f"### {eid} {status_badge(L(e['status']))} {src_badge(e['is_sample'])}",
                   unsafe_allow_html=True)
        with act:
            x, y = st.columns(2)
            if e["status"] != "Resolved":
                if x.button("Resolver excepción", key=f"btn_res_{eid}", type="primary"):
                    open_dialog(f"Resolver {eid}", resolver_body, eid, width="small")
            else:
                x.markdown(status_badge("Resuelta"), unsafe_allow_html=True)
            if y.button("Crear tarea", key=f"btn_task_exc_{eid}"):
                open_dialog(f"Crear tarea para {eid}", tarea_excepcion_body, eid)
        st.markdown(exc_due_html(e["due_date"], e["status"], window), unsafe_allow_html=True)
        c = st.columns(4)
        c[0].metric("Tipo", L(e["exc_type"]))
        c[1].metric("Responsable", L(e["assignee"]))
        c[2].metric("Creada", fdate(e["created_date"]))
        c[3].metric("Fecha límite", fdate(e["due_date"]))
        if e["resolved_at"]:
            st.markdown(f'<div class="muted">Resuelta el {fdate(e["resolved_at"])}</div>', unsafe_allow_html=True)
        st.write(e["description"])
        b1, b2 = st.columns(2)
        if e["shipment_id"]:
            b1.button(f"Abrir envío {e['shipment_id']}", key="exc_open_ship", on_click=goto, args=("Shipments",),
                      kwargs={"sel_shipment": e["shipment_id"], "ship_view": "detail"})
        if pd.notna(e["batch_id"]):
            b2.button(f"Abrir lote {e['batch_code']}", key="exc_open_batch", on_click=goto,
                      args=("Batches & Products",), kwargs={"sel_batch": int(e["batch_id"]), "bat_view": "lookup"})

    tdf = q("SELECT * FROM tasks WHERE exception_id=? ORDER BY due_at", (eid,))
    with st.expander(f"Tareas relacionadas ({len(tdf)})", expanded=not tdf.empty):
        if tdf.empty:
            empty_state("Esta excepción no tiene tareas.", "Crea una con el botón Crear tarea.", None)
        else:
            task_table(tdf, None, None, True, window)
    with st.expander("Actualizar excepción"):
        fs = Slots()
        with st.form(f"edit_exc_{eid}"):
            c1, c2 = st.columns(2)
            status = c1.selectbox("Estado", EXC_STATUSES, index=EXC_STATUSES.index(e["status"]), format_func=L)
            etype = c2.selectbox("Tipo", EXC_TYPES, index=EXC_TYPES.index(e["exc_type"]), format_func=L)
            c3, c4 = st.columns(2)
            opts = assignee_options(e["assignee"])
            assignee = c3.selectbox("Responsable", opts, index=opts.index(e["assignee"] or UNASSIGNED), format_func=L)
            due = field(fs, "due", c4, "date_input", "Fecha límite", value=parse_date(e["due_date"]))
            desc = field(fs, "desc", None, "text_area", "Descripción", value=e["description"])
            rnotes = field(fs, "rnotes", None, "text_area", "Notas de resolución", value=e["resolution_notes"] or "")
            ok = st.form_submit_button("Guardar cambios", type="primary")
            fs.end()
        if ok:
            errs = []
            if len(desc.strip()) < 5:
                errs.append(("desc", "Describe la excepción (mínimo 5 caracteres)."))
            if status == "Resolved" and not rnotes.strip():
                errs.append(("rnotes", "Las notas de resolución son obligatorias para marcarla como Resuelta."))
            if due < parse_date(e["created_date"]):
                errs.append(("due", "La fecha límite no puede ser anterior a la fecha de creación."))
            if not fs.show(errs):
                with saving():
                    update_exception(eid, etype, desc, status, assignee, due, rnotes, st.session_state.current_user)
                flash(f"Excepción {eid} actualizada.")
                st.rerun()
    with st.expander("Notas"):
        notes_panel("exception", eid, f"exc_note_{eid}")


# ---------------------------------------------------------------------------
# Página: Tareas (Notification)
# ---------------------------------------------------------------------------
TASK_SORT = {"Vence": "due_at", "Tarea": "title", "Modo": "mode", "Responsable": "assignee", "Estado": "status",
             "Tipo": "task_type", "ID": "id"}
SORT_HEADER = {"Vence": "Vence", "Tarea": "Tarea", "Tipo": "Tarea", "ID": "Tarea", "Modo": "Modo",
               "Responsable": "Responsable", "Estado": "Estado"}
TASK_HEADERS = ["Tarea", "Modo", "Responsable", "Estado", "Vence"]
DUE_FILTERS = {"Any": "Cualquier fecha", "Overdue": "Vencidas", "Due today": "Vencen hoy",
               "Next 7 days": "Próximos 7 días", "This month": "Este mes", "Custom range": "Rango personalizado"}
STATUS_FILTERS = {"Open": "Abiertas", "All": "Todas", "To Do": "Por hacer",
                  "In Progress": "En curso", "Done": "Hechas"}
TASK_FILTER_DEFAULTS = {"tf_type": "All", "tf_mode": "All", "tf_status": "Open", "tf_who": "All",
                        "tf_due": "Any", "tf_sort": "Vence", "tf_order": "Ascendente"}


def task_table(df: pd.DataFrame, sorted_label, sorted_header_unused, ascending, window):
    if df.empty:
        st.markdown('<div class="muted">No hay tareas para mostrar.</div>', unsafe_allow_html=True)
        return
    
    # Render headers
    headers = ["Tarea", "Modo", "Responsable", "Estado", "Vence", ""]
    st.markdown(
        f'<div class="ops-scroll"><table class="ops-table"><thead><tr>'
        + "".join(f'<th>{h}</th>' for h in headers)
        + '</tr></thead><tbody>', unsafe_allow_html=True
    )
    
    # Render rows
    for r in df.itertuples():
        passive = r.mode == "Passive"
        links = " | ".join(x for x in [r.exception_id, r.shipment_id] if x)
        title_html = f"<b>{esc(r.title)}</b><div class='muted'>{esc(r.id)} | {esc(L(r.task_type))} {src_badge(r.is_sample)}</div>"
        if passive:
            title_html += f'<div class="muted">Bloqueada por: {esc(r.blocked_by)}</div>'
        if links:
            title_html += f'<div class="muted">{esc(links)}</div>'
        
        row_class = "passive" if passive else "activerow"
        
        st.markdown(
            f'<tr class="{row_class}">'
            f'<td>{title_html}</td>'
            f'<td>{status_badge(L(r.mode))}</td>'
            f'<td>{esc(L(r.assignee))}</td>'
            f'<td>{status_badge(L(r.status))}</td>'
            f'<td>{task_due_html(r.due_at, r.status, window)}</td>'
            f'<td>', 
            unsafe_allow_html=True
        )
        
        # Streamlit button for the row (needs to be in a column to not break HTML)
        if st.button("Abrir", key=f"open_ws_{r.id}"):
            st.session_state["_set_nav"] = "Ticket Workspace"
            st.session_state["_set_sel_task"] = r.id
            st.rerun()
            
        st.markdown('</td></tr>', unsafe_allow_html=True)

    st.markdown('</tbody></table></div>', unsafe_allow_html=True)


def shift_month(delta: int):
    m = st.session_state["cal_month"]
    idx = m.year * 12 + (m.month - 1) + delta
    st.session_state["cal_month"] = dt.date(idx // 12, idx % 12 + 1, 1)


def reset_task_filters():
    for k, v in TASK_FILTER_DEFAULTS.items():
        st.session_state[k] = v
    # Campos añadidos después de TASK_FILTER_DEFAULTS: sin ellos el reset es parcial.
    st.session_state["tf_prio"] = "All"
    st.session_state["tf_range"] = (today(), today() + dt.timedelta(days=7))
    st.session_state["tk_search_real"] = ""

PRIO_COLORS = {
    "Low":    ("#EAECF0", "#344054", "●"),
    "Medium": ("#FEF0C7", "#B54708", "●"),
    "High":   ("#FEE4E2", "#912018", "●"),
}


def prio_badge(p: str) -> str:
    bg, fg, dot = PRIO_COLORS.get(p, PRIO_COLORS["Medium"])
    return (f'<span class="tk-prio" style="background:{bg};color:{fg}">'
            f'<span>{dot}</span>{esc(PRIORITY_ES.get(p, p))}</span>')


def prio_rank(p: str) -> int:
    return {"High": 0, "Medium": 1, "Low": 2}.get(p, 1)


TICKET_LIST_CSS = """
/* ===== Ticket (listado + detalle) — namespaced tk-* ===== */
.tk-header { display:flex; align-items:center; gap:12px; margin-bottom:14px; }
.tk-title { font-size:1.7rem; font-weight:800; color: var(--ops-text); margin:0; }
.tk-spacer { flex:1; }
.tk-icon-btn { width:36px; height:36px; border-radius:8px; border:1px solid var(--ops-border-strong);
  background: var(--ops-surface); color: var(--ops-text); cursor:pointer; display:inline-flex; align-items:center; justify-content:center; }
.tk-primary { background: var(--ops-accent); color:#fff; border:1px solid var(--ops-accent); border-radius:8px;
  padding:9px 16px; font-weight:600; font-size:.88rem; cursor:pointer; }
.tk-primary:hover { background: var(--ops-accent-dark); border-color: var(--ops-accent-dark); }
.tk-toolbar { display:flex; gap:10px; align-items:center; padding:12px 16px; border:1px solid var(--ops-border);
  border-radius:10px; background: var(--ops-surface); margin-bottom:12px; }
.tk-chip { display:inline-flex; align-items:center; gap:6px; padding:6px 12px; border:1px solid var(--ops-border);
  border-radius:8px; font-size:.82rem; color: var(--ops-text); background: var(--ops-surface); cursor:pointer; font-weight:600; }
.tk-chip:hover { background: var(--ops-surface2); }
.tk-table-wrap { border:1px solid var(--ops-border); border-radius:12px; overflow:hidden; background: var(--ops-surface); }
table.tk-table { width:100%; border-collapse:separate; border-spacing:0; font-size:.85rem; }
table.tk-table th { text-align:left; padding:10px 14px; background: var(--ops-surface); border-bottom:1px solid var(--ops-border);
  font-size:.72rem; font-weight:600; letter-spacing:.03em; text-transform:uppercase; color: var(--ops-muted-fg); white-space:nowrap; }
table.tk-table td { padding:12px 14px; border-bottom:1px solid var(--ops-border); color: var(--ops-text); vertical-align:middle; }
table.tk-table tr:last-child td { border-bottom:none; }
table.tk-table tr.tk-row:hover td { background: var(--ops-surface2); cursor:pointer; }
table.tk-table tr.tk-row.selected td { background: var(--ops-accent-soft); }
.tk-id { font-weight:700; color: var(--ops-text); }
.tk-subj { color: var(--ops-text); }
.tk-prio { display:inline-flex; align-items:center; gap:6px; padding:3px 10px; border-radius:999px; font-size:.72rem; font-weight:600; }
.tk-type { display:inline-flex; align-items:center; gap:4px; font-size:.8rem; color: var(--ops-text); }
.tk-focus { display:flex; align-items:center; gap:6px; font-size:.82rem; color: var(--ops-muted-fg); }
.tk-empty { padding:32px; text-align:center; color: var(--ops-muted-fg); font-size:.9rem; }
"""

TICKET_LIST_CSS_V2 = """
/* =========================================================================
   Ticket · listado — Streamlit 1.64 (react-aria). Los controles YA NO usan
   data-baseweb: selectbox = [data-testid="stSelectbox"] [role="group"],
   input = [data-testid="stTextInputRootElement"]. Todo va acotado a
   .st-key-tk_* / .st-key-tf_* y a clases .tk-*, sin fugas al resto de páginas.
   ========================================================================= */

/* ---------- 1. Iconos: Material Symbols, que Streamlit ya carga ---------- */
.st-key-tk_search_real [data-testid="stTextInputRootElement"]::before,
.st-key-tf_who [role="group"]::before,
.st-key-tf_status [role="group"]::before,
.st-key-tf_due [role="group"]::before,
.st-key-tf_prio [role="group"]::before {
    position: absolute; left: 8px; top: 50%; transform: translateY(-50%);
    font-family: "Material Symbols Rounded" !important;
    font-size: 16px; font-weight: 400; font-style: normal; line-height: 1;
    letter-spacing: 0; color: var(--ops-muted-fg, #667085);
    pointer-events: none;
}
.st-key-tk_search_real [data-testid="stTextInputRootElement"]::before { content: "search"; }
.st-key-tf_who [role="group"]::before { content: "person"; }
.st-key-tf_status [role="group"]::before { content: "check_circle"; }
.st-key-tf_due [role="group"]::before { content: "calendar_today"; }
.st-key-tf_prio [role="group"]::before { content: "flag"; }

/* ---------- 2. Cabecera: acciones compactas ---------- */
.st-key-tk_focus_btn button,
.st-key-tk_more button {
    min-height: 36px !important; height: 36px !important;
    border-radius: 8px !important; padding: 0 12px !important;
    font-size: .84rem !important; font-weight: 600 !important;
    box-shadow: none !important;
}
.st-key-tk_more button {
    border: 1px solid transparent !important;
    background: transparent !important;
    color: var(--ops-muted-fg, #667085) !important;
    padding: 0 8px !important; font-size: 1rem !important;
}
.st-key-tk_more button:hover {
    background: var(--ops-surface2, #F2F4F7) !important;
    color: var(--ops-text, #1D2939) !important;
    border-color: transparent !important;
}
.st-key-tk_more [data-testid="stIconMaterial"] { display: none !important; }
.st-key-tk_add_ticket button {
    min-height: 36px !important; height: 36px !important;
    border-radius: 8px !important; padding: 0 16px !important;
    font-size: .84rem !important; font-weight: 600 !important;
    background: var(--ops-accent, #12B76A) !important;
    border: 1px solid var(--ops-accent, #12B76A) !important;
    color: #fff !important; box-shadow: none !important;
}
.st-key-tk_add_ticket button:hover {
    background: var(--ops-accent-dark, #039855) !important;
    border-color: var(--ops-accent-dark, #039855) !important;
}
.st-key-tk_focus_btn button [data-testid="stIconMaterial"],
.st-key-tk_focus_btn button span[data-testid="stIconMaterial"] { font-size: 17px !important; }

/* ---------- 3. Selector de vista: segmented control discreto ---------- */
.st-key-task_view [data-testid="stButtonGroup"] { display: inline-flex; }
.st-key-task_view [role="radiogroup"] {
    display: inline-flex; align-items: center; gap: 2px; padding: 3px;
    background: var(--ops-surface2, #F2F4F7);
    border: 1px solid var(--ops-border, #EAECF0); border-radius: 9px;
}
.st-key-task_view button[data-variant="segmented_control"] {
    min-height: 26px !important; height: 26px !important; padding: 0 12px !important;
    border: none !important; border-radius: 7px !important;
    background: transparent !important; box-shadow: none !important;
    font-size: .82rem !important; font-weight: 600 !important;
    color: var(--ops-muted-fg, #667085) !important;
}
.st-key-task_view button[data-variant="segmented_control"]:hover {
    color: var(--ops-text, #1D2939) !important;
}
.st-key-task_view button[data-variant="segmented_control"][aria-checked="true"] {
    background: var(--ops-surface, #fff) !important;
    color: var(--ops-text, #1D2939) !important;
    box-shadow: 0 1px 2px rgba(16, 24, 40, .08) !important;
}

/* ---------- 4. Barra: una sola superficie ---------- */
.st-key-tk_top_bar {
    background: var(--ops-surface, #fff);
    border: 1px solid var(--ops-border, #EAECF0);
    border-radius: 10px;
    padding: 5px 12px;
    margin: 2px 0 12px;
    box-shadow: 0 1px 2px rgba(16, 24, 40, .04);
}
.st-key-tk_top_bar [data-testid="stHorizontalBlock"] {
    gap: 0 !important; align-items: center !important; flex-wrap: nowrap !important;
}
.st-key-tk_top_bar [data-testid="stColumn"] { padding: 0 !important; min-width: 0 !important; }

/* Divisor vertical fino entre el buscador y cada filtro */
.st-key-tf_who, .st-key-tf_status, .st-key-tf_due, .st-key-tf_prio, .st-key-tk_filters {
    position: relative; padding-left: 11px !important;
}
.st-key-tf_who::before, .st-key-tf_status::before, .st-key-tf_due::before,
.st-key-tf_prio::before, .st-key-tk_filters::before {
    content: ""; position: absolute; left: 0; top: 50%; transform: translateY(-50%);
    width: 1px; height: 18px; background: var(--ops-border, #EAECF0);
}

/* Sin caja propia: el único borde es el de la tarjeta */
.st-key-tk_top_bar [role="group"],
.st-key-tk_top_bar [data-testid="stTextInputRootElement"] {
    position: relative;
    background: transparent !important;
    border: 1px solid transparent !important;
    box-shadow: none !important;
    border-radius: 8px !important;
    height: 34px !important; min-height: 34px !important;
}
.st-key-tk_top_bar [role="group"]:hover,
.st-key-tk_top_bar [data-testid="stTextInputRootElement"]:hover {
    border-color: var(--ops-border, #EAECF0) !important;
}
.st-key-tk_top_bar [role="group"]:focus-within,
.st-key-tk_top_bar [data-testid="stTextInputRootElement"]:focus-within {
    border-color: var(--ops-accent, #12B76A) !important;
    box-shadow: 0 0 0 1px var(--ops-accent, #12B76A) !important;
}
.st-key-tk_top_bar input[role="combobox"] {
    height: 32px !important; padding-left: 26px !important;
    font-size: .85rem !important; background: transparent !important;
}
.st-key-tk_top_bar [data-testid="stTextInputField"] {
    height: 32px !important; min-height: 32px !important;
    padding: 0 8px 0 28px !important; font-size: .85rem !important;
}
.st-key-tk_top_bar [data-testid="stPopoverButton"] {
    min-height: 34px !important; height: 34px !important;
    border: 1px solid transparent !important; border-radius: 8px !important;
    background: transparent !important; box-shadow: none !important;
    color: var(--ops-muted-fg, #667085) !important;
    font-size: .85rem !important; font-weight: 600 !important;
    padding: 0 8px !important; justify-content: flex-start !important;
}
.st-key-tk_top_bar [data-testid="stPopoverButton"]:hover {
    border-color: var(--ops-border, #EAECF0) !important;
    color: var(--ops-text, #1D2939) !important;
}
.st-key-tk_top_bar [data-testid="stPopoverButton"] p { font-size: .85rem !important; }
.st-key-tk_top_bar [data-testid="stPopoverButton"] [data-testid="stIconMaterial"] {
    font-size: 17px !important;
}

/* ---------- 5. Tabla ---------- */
.st-key-tk_rows {
    border: 1px solid var(--ops-border, #EAECF0);
    border-radius: 12px;
    background: var(--ops-surface, #fff);
    overflow: hidden;
    gap: 0 !important;
}
.st-key-tk_head {
    background: var(--ops-surface2, #F9FAFB);
    border-bottom: 1px solid var(--ops-border, #EAECF0);
}
.st-key-tk_head [data-testid="stHorizontalBlock"],
.st-key-tk_rows [class*="st-key-tk_row_"] [data-testid="stHorizontalBlock"] {
    gap: 0 !important; align-items: center !important;
}
.st-key-tk_head [data-testid="stColumn"],
.st-key-tk_rows [class*="st-key-tk_row_"] [data-testid="stColumn"] {
    padding: 0 !important; min-width: 0 !important;
}
.st-key-tk_head { padding: 9px 14px !important; }
.st-key-tk_rows [class*="st-key-tk_row_"] {
    padding: 5px 14px !important;
    border-bottom: 1px solid var(--ops-border, #EAECF0);
    transition: background .12s ease;
}
.st-key-tk_rows [class*="st-key-tk_row_"]:last-child { border-bottom: none; }
.st-key-tk_rows [class*="st-key-tk_row_"]:hover { background: var(--ops-surface2, #F9FAFB); }
.st-key-tk_rows [data-testid="stMarkdownContainer"] p { margin: 0 !important; }
.st-key-tk_rows .stCheckbox, .st-key-tk_rows .stCheckbox label { min-height: 0 !important; margin: 0 !important; }

/* Asunto como enlace, no como botón */
.st-key-tk_rows [class*="st-key-tk_open_"] button {
    min-height: 0 !important; height: auto !important; width: 100% !important;
    padding: 0 !important; border: none !important; background: transparent !important;
    box-shadow: none !important; justify-content: flex-start !important;
    text-align: left !important; font-weight: 500 !important;
    font-size: .84rem !important; line-height: 1.25 !important;
    color: var(--ops-text, #1D2939) !important;
}
.st-key-tk_rows [class*="st-key-tk_open_"] button:hover {
    color: var(--ops-accent-dark, #039855) !important;
}
.st-key-tk_rows [class*="st-key-tk_open_"] button p {
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap; margin: 0 !important;
}
/* Menú ⋯ de cada fila */
.st-key-tk_rows [data-testid="stPopoverButton"] {
    min-height: 26px !important; height: 26px !important; width: 26px !important;
    padding: 0 !important; border: none !important; background: transparent !important;
    color: var(--ops-muted-fg, #667085) !important; box-shadow: none !important;
}
.st-key-tk_rows [data-testid="stPopoverButton"]:hover {
    background: var(--ops-surface2, #F2F4F7) !important;
    color: var(--ops-text, #1D2939) !important;
}
.st-key-tk_rows [data-testid="stPopoverButton"] [data-testid="stIconMaterial"] {
    display: none !important;
}

/* ---------- 6. Celdas ---------- */
.tk-th {
    font-size: .7rem; font-weight: 600; letter-spacing: .04em;
    text-transform: uppercase; color: var(--ops-muted-fg, #667085); white-space: nowrap;
}
.tk-cell {
    font-size: .83rem; color: var(--ops-text, #1D2939);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.tk-id { font-weight: 600; color: var(--ops-accent-dark, #039855); }
.tk-client { display: inline-flex; align-items: center; gap: 8px; min-width: 0; }
.tk-av {
    width: 24px; height: 24px; border-radius: 50%; flex: none;
    background: var(--ops-accent-soft, #ECFDF3); color: var(--ops-accent-dark, #039855);
    font-size: .62rem; font-weight: 700;
    display: inline-flex; align-items: center; justify-content: center;
}
.tk-prio {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 2px 9px; border-radius: 999px;
    font-size: .72rem; font-weight: 600; white-space: nowrap; line-height: 1.5;
}
.tk-type {
    display: inline-flex; align-items: center; gap: 6px; max-width: 100%;
    font-size: .82rem; color: var(--ops-text, #1D2939);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    border: none; background: none; padding: 0;
}
.tk-dot { color: var(--ops-muted-fg, #667085); font-size: .55rem; flex: none; }
.tk-foot { font-size: .78rem; color: var(--ops-muted-fg, #667085); margin: 8px 2px 0; }
.tk-empty {
    padding: 40px 20px; text-align: center;
    color: var(--ops-muted-fg, #667085); font-size: .9rem;
}
.tk-table-wrap {
    border: 1px solid var(--ops-border, #EAECF0); border-radius: 12px;
    background: var(--ops-surface, #fff);
}

"""


def _md_safe(s) -> str:
    """Escapa caracteres markdown para usar texto libre como etiqueta de st.button."""
    return re.sub(r'([\\`*_\[\]$~#|<>])', r'\\\1', str(s))
 
 
def _initials(name) -> str:
    parts = [p for p in str(name).replace("-", " ").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"
 
 
def _toggle_pin(tid, title=""):
    pins = dict(st.session_state.get("pinned_tickets", {}))
    if tid in pins:
        pins.pop(tid)
    else:
        pins[tid] = str(title)
    st.session_state["pinned_tickets"] = pins
 
 
def _toggle_focus():
    st.session_state["tk_focus"] = not st.session_state.get("tk_focus", False)


def _clear_pins():
    """Quita todos los tickets fijados (equivalente al 'Unpin All' del sidebar)."""
    st.session_state["pinned_tickets"] = {}


def _tk_who_label(x):
    """Nombre del filtro cuando está en su valor por defecto; valor cuando filtra."""
    if x == "All":
        return "Cliente"
    if x == "Me":
        return "Mis tickets"
    return L(x)


def _tk_due_label(x):
    return "Vence" if x == "Any" else DUE_FILTERS.get(x, str(x))


def _tk_prio_label(p):
    return "Prioridad" if p == "All" else PRIORITY_ES.get(p, p)


def _tk_filters_label() -> str:
    """Etiqueta del popover, con contador de filtros avanzados activos."""
    n = int(st.session_state.get("tf_type", "All") != "All") + \
        int(st.session_state.get("tf_mode", "All") != "All")
    return f"Filtros · {n}" if n else "Filtros"
 
 
def page_tasks():
    """Seccion Ticket: listado estilo helpdesk. Tickets = tasks.
 
    Conserva: view_switch (list/calendar/new), filtros tf_*, calendar_view, task_form,
    navegacion al Ticket Workspace via goto(...).
    Nuevo: toolbar unica, filtros en una fila, filas con badges/avatar/menu, fijados, Focus Mode.
    """
     # Resalta "Ticket" en la sidebar
    st.markdown("<style>" + TICKET_LIST_CSS_V2 + "</style>", unsafe_allow_html=True)

    user, t = st.session_state.current_user, today()
    tasks = q("SELECT * FROM tasks ORDER BY created_at DESC, id DESC")

    # --- 1. Cabecera: título | selector de vista | acciones ---
    focus = st.session_state.get("tk_focus", False)
    h_title, h_tabs, h_actions = st.columns([0.95, 3.55, 3.5], vertical_alignment="center")
    h_title.markdown('<div class="page-title">Ticket</div>', unsafe_allow_html=True)
    with h_tabs:
        view = view_switch("task_view", {"list": "Lista de tickets", "calendar": "Calendario",
                                         "new": "Nuevo ticket"})
    with h_actions:
        with st.container(horizontal=True, horizontal_alignment="right", gap="xsmall"):
            with st.popover("⋯", key="tk_more"):
                st.button("Limpiar filtros", key="tk_menu_reset", on_click=reset_task_filters,
                          use_container_width=True)
                st.button("Quitar fijados", key="tk_menu_unpin", on_click=_clear_pins,
                          disabled=not st.session_state.get("pinned_tickets"),
                          use_container_width=True)
            st.button("Salir de Focus" if focus else "Focus Mode", key="tk_focus_btn",
                      icon=":material/open_in_full:", on_click=_toggle_focus)
            if st.button("Add Ticket", key="tk_add_ticket", type="primary"):
                st.session_state["_set_task_view"] = "new"
                st.rerun()

    # --- 3. Inicializar filtros (siempre, antes de renderizar) ---
    for k, v in TASK_FILTER_DEFAULTS.items():
        st.session_state.setdefault(k, v)
    st.session_state.setdefault("tf_range", (t, t + dt.timedelta(days=7)))
    st.session_state.setdefault("tf_prio", "All")

    # --- 4. Barra unificada: buscador (izq) + filtros (der). Se renderiza SIEMPRE
    #        (así tf_* no se purga) y se oculta con CSS cuando no aplica. ---
    with st.container(key="tk_top_bar"):
        c_search, c_who, c_status, c_due, c_prio, c_more = st.columns(
            [2.3, 1.2, 1.3, 1.2, 1.15, 0.9], vertical_alignment="center")
        search_q = c_search.text_input("Buscar", placeholder="Buscar ticket...",
                                       label_visibility="collapsed", key="tk_search_real")
        who = c_who.selectbox("Cliente", ["All", "Me", UNASSIGNED] + team(), key="tf_who",
                              format_func=_tk_who_label, label_visibility="collapsed")
        status = c_status.selectbox("Estado", list(STATUS_FILTERS), key="tf_status",
                                    format_func=lambda x: STATUS_FILTERS.get(x, str(x)),
                                    label_visibility="collapsed")
        due_f = c_due.selectbox("Vence", list(DUE_FILTERS), key="tf_due",
                                format_func=_tk_due_label, label_visibility="collapsed")
        prio_f = c_prio.selectbox("Prioridad", ["All", "High", "Medium", "Low"], key="tf_prio",
                                  format_func=_tk_prio_label, label_visibility="collapsed")
        with c_more.popover(_tk_filters_label(), key="tk_filters", use_container_width=True):
            ttype = st.selectbox("Tipo", ["All"] + TASK_TYPES, format_func=L, key="tf_type")
            mode = st.radio("Activas / pasivas", ["All", "Active", "Passive"], horizontal=True,
                            format_func=lambda x: {"All": "Todas", "Active": "Activas",
                                                   "Passive": "Pasivas"}[x], key="tf_mode")
            sort_col = st.selectbox("Ordenar por", list(TASK_SORT), key="tf_sort")
            asc = st.radio("Sentido", ["Ascendente", "Descendente"], horizontal=True,
                           key="tf_order") == "Ascendente"

    # Fuera de la tarjeta: el rango personalizado no debe deformar la barra.
    custom = None
    if due_f == "Custom range":
        custom = st.date_input("Vence entre", key="tf_range")

    # --- 5. Ocultación por CSS (un solo bloque) ---
    hide_css = ""
    if focus:
        hide_css += ('section[data-testid="stSidebar"],'
                     '[data-testid="stSidebarCollapsedControl"],'
                     '.st-key-tk_top_bar,.st-key-task_view{display:none}')
    if view != "list":
        hide_css += '.st-key-tk_top_bar{display:none}'
    if hide_css:
        st.markdown(f"<style>{hide_css}</style>", unsafe_allow_html=True)

    # --- 6. Vistas especiales (después de renderizar los widgets) ---
    if view == "calendar":
        calendar_view(tasks)
        return
    if view == "new":
        with st.container(border=True):
            st.markdown('<div class="tw-sec-t" style="margin-bottom:12px;">Create New Ticket</div>',
                        unsafe_allow_html=True)
            task_form("new_task")
        return
 
    # --- Filtrado (sin cambios de logica) ---
    f = tasks.copy()
    if search_q and search_q.strip():
        m = search_q.strip()
        f = f[f.title.astype(str).str.contains(m, case=False, regex=False, na=False) |
        f.id.astype(str).str.contains(m, case=False, regex=False, na=False)]
    if ttype != "All":
        f = f[f.task_type == ttype]
    if mode != "All":
        f = f[f["mode"] == mode]
    if prio_f != "All" and "priority" in f.columns:
        f = f[f["priority"] == prio_f]
    if status == "Open":
        f = f[f.status != "Done"]
    elif status != "All":
        f = f[f.status == status]
    if who != "All":
        f = f[f.assignee == (user if who == "Me" else who)]
    due_date = f.due_at.str[:10]
    if due_f == "Overdue":
        f = f[(f.due_at < now().strftime("%Y-%m-%d %H:%M")) & (f.status != "Done")]
    elif due_f == "Due today":
        f = f[due_date == t.isoformat()]
    elif due_f == "Next 7 days":
        f = f[(due_date >= t.isoformat()) & (due_date <= (t + dt.timedelta(days=7)).isoformat())]
    elif due_f == "This month":
        f = f[due_date.str[:7] == t.strftime("%Y-%m")]
    elif due_f == "Custom range" and custom and len(custom) == 2:
        f = f[(due_date >= custom[0].isoformat()) & (due_date <= custom[1].isoformat())]
    f = f.sort_values(TASK_SORT[sort_col], ascending=asc, kind="stable")
 
    overdue = int(((f.due_at < now().strftime("%Y-%m-%d %H:%M")) & (f.status != "Done")).sum())
 
    if f.empty:
        st.markdown('<div class="tk-table-wrap"><div class="tk-empty">No hay tickets con estos filtros.</div></div>',
                    unsafe_allow_html=True)
        return
 
    # --- Tabla por filas: un contenedor con key por fila ---
    g = f.reset_index(drop=True)
    limit = st.session_state.setdefault("tk_limit", 25)
    pins = st.session_state.setdefault("pinned_tickets", {})
    W = [0.4, 0.95, 2.4, 1.05, 1.8, 1.55, 1.15, 0.4]
 
    with st.container(key="tk_rows"):
        with st.container(key="tk_head"):
            hc = st.columns(W, vertical_alignment="center")
            for col, name in zip(hc, ["", "Ticket ID", "Subject", "Priority", "Type", "Client",
                                      "Request Date", ""]):
                col.markdown(f'<div class="tk-th">{name}</div>', unsafe_allow_html=True)
 
        for r in g.head(limit).itertuples(index=False):
            raw_id, tid, title = r.id, str(r.id), str(r.title)
            p = getattr(r, "priority", None)
            if not isinstance(p, str) or not p:
                p = "Medium"
            client = r.assignee if isinstance(r.assignee, str) and r.assignee else "-"
            go_kw = {"sel_task": raw_id}
 
            with st.container(key=f"tk_row_{tid}"):
                c = st.columns(W, vertical_alignment="center")
                c[0].checkbox("Seleccionar", key=f"tk_chk_{tid}", label_visibility="collapsed")
                star = "★ " if tid in pins else ""
                c[1].markdown(f'<div class="tk-cell tk-id">{star}{esc(tid)}</div>', unsafe_allow_html=True)
                _parent = getattr(r, "parent_id", "") or ""
                _label = f"↳ {title}" if _parent else title
                _help = f"Creada desde {_parent} · {title}" if _parent else title
                c[2].button(_md_safe(_label), key=f"tk_open_{tid}", help=_help, on_click=goto,
                            args=("Ticket Workspace",), kwargs=go_kw)
                c[3].markdown(prio_badge(p), unsafe_allow_html=True)
                c[4].markdown(f'<span class="tk-type" title="{esc(L(r.task_type))}">'
                              f'<span class="tk-dot">◆</span>{esc(L(r.task_type))}</span>',
                              unsafe_allow_html=True)
                c[5].markdown(f'<span class="tk-client"><span class="tk-av">{esc(_initials(client))}</span>'
                              f'<span class="tk-cell">{esc(client)}</span></span>', unsafe_allow_html=True)
                c[6].markdown(f'<div class="tk-cell">{esc(fdate(r.created_at))}</div>', unsafe_allow_html=True)
                with c[7].popover("⋯"):
                    st.button("Abrir ticket", key=f"tk_menu_open_{tid}", on_click=goto,
                              args=("Ticket Workspace",), kwargs=go_kw, use_container_width=True)
                    st.button("Quitar de fijados" if tid in pins else "Fijar ticket",
                              key=f"tk_menu_pin_{tid}", on_click=_toggle_pin, args=(tid, title),
                              use_container_width=True)
 
    st.markdown(
        f'<div class="tk-foot">{len(f)} ticket(s) · '
        f'{int((f["mode"] == "Active").sum())} activos · '
        f'{int((f["mode"] == "Passive").sum())} pasivos · {overdue} vencidos</div>',
        unsafe_allow_html=True)

    if len(g) > limit:
        st.button(f"Mostrar más ({len(g) - limit} restantes)", key="tk_more",
                  on_click=lambda: st.session_state.update(tk_limit=limit + 25))


def _tk_render_table(df: pd.DataFrame, window: int):
    """Tabla HTML con las columnas del mockup (Ticket ID, Subject, Priority, Type, Client, Request Date)."""
    sel = st.session_state.get("sel_task")
    html = ['<div class="tk-table-wrap"><table class="tk-table"><thead><tr>'
            '<th></th><th>Ticket ID</th><th>Subject</th><th>Priority</th><th>Type</th>'
            '<th>Client</th><th>Request Date</th></tr></thead><tbody>']
    for r in df.itertuples():
        prio = getattr(r, "priority", "Medium") or "Medium"
        is_sel = "selected" if r.id == sel else ""
        html.append(
            f'<tr class="tk-row {is_sel}" data-id="{esc(r.id)}">'
            f'<td>☐</td>'
            f'<td><span class="tk-id">{esc(r.id)}</span></td>'
            f'<td><span class="tk-subj">{esc(r.title)}</span></td>'
            f'<td>{prio_badge(prio)}</td>'
            f'<td><span class="tk-type">◆ {esc(L(r.task_type))}</span></td>'
            f'<td>{esc(r.assignee or "—")}</td>'
            f'<td>{esc(fdate(r.created_at))}</td>'
            f'</tr>'
        )
    html.append('</tbody></table></div>')
    st.markdown("".join(html), unsafe_allow_html=True)


def _tk_row_actions(df: pd.DataFrame, window: int):
    """Acciones por fila: abrir en workspace, marcar hecha, transferir, merge, borrar."""
    st.markdown('<div class="muted" style="margin-top:8px">Acciones por ticket</div>',
                unsafe_allow_html=True)
    for r in df.itertuples():
        c1, c2, c3, c4 = st.columns([5, 1, 1, 1], vertical_alignment="center")
        c1.markdown(f'<span class="muted" style="font-size:.82rem"><b>{esc(r.id)}</b> · '
                    f'{esc(r.title)} · {esc(r.assignee or "—")}</span>', unsafe_allow_html=True)
        if r.status != "Done" and c2.button("Cerrar", key=f"tk_done_{r.id}", use_container_width=True):
            mark_task_done(r.id)
            st.rerun()
        if c3.button("Transferir", key=f"tk_tr_{r.id}", use_container_width=True):
            _tk_transfer_dialog(r.id)
        if c4.button("Merge", key=f"tk_mg_{r.id}", use_container_width=True):
            _tk_merge_dialog(r.id)


def _tk_transfer_dialog(tid: str):
    @st.dialog(f"Transferir {tid}", width="small")
    def _d():
        tk = one("SELECT assignee FROM tasks WHERE id=?", (tid,))
        opts = [m for m in team() if m != tk["assignee"]] or [UNASSIGNED]
        new = st.selectbox("Nuevo responsable", opts, key=f"tk_tr_new_{tid}")
        if st.button("Confirmar transferencia", type="primary", key=f"tk_tr_ok_{tid}"):
            run("UPDATE tasks SET assignee=? WHERE id=?", (new, tid))
            add_note("task", tid, st.session_state.current_user,
                     f"Transferido de {tk['assignee']} a {new}.")
            flash(f"Ticket {tid} transferido a {new}.")
            st.rerun()
    _d()


def _tk_merge_dialog(tid: str):
    @st.dialog(f"Vincular duplicado a {tid}", width="medium")
    def _d():
        others = q("SELECT id, title FROM tasks WHERE id!=? AND status!='Done' ORDER BY created_at DESC", (tid,))
        if others.empty:
            st.info("No hay otros tickets abiertos para vincular.")
            return
        lab = {r.id: f"{r.id} · {r.title}" for r in others.itertuples()}
        src = st.selectbox("Ticket duplicado (origen)", list(others.id), format_func=lab.get,
                           key=f"tk_mg_src_{tid}")
        st.caption("El origen se marcará como Done y se copiarán excepción y envío al destino, si el destino no los tiene.")
        if st.button("Confirmar merge", type="primary", key=f"tk_mg_ok_{tid}"):
            src_row = one("SELECT * FROM tasks WHERE id=?", (src,))
            dst_row = one("SELECT * FROM tasks WHERE id=?", (tid,))
            upd = []
            params = []
            if src_row["exception_id"] and not dst_row["exception_id"]:
                upd.append("exception_id=?"); params.append(src_row["exception_id"])
            if src_row["shipment_id"] and not dst_row["shipment_id"]:
                upd.append("shipment_id=?"); params.append(src_row["shipment_id"])
            if upd:
                params.append(tid)
                run(f"UPDATE tasks SET {', '.join(upd)} WHERE id=?", tuple(params))
            mark_task_done(src)
            add_note("task", tid, st.session_state.current_user, f"Ticket {src} fusionado en {tid}.")
            flash(f"Ticket {src} fusionado en {tid}.")
            st.rerun()
    _d()


def _tk_render_detail(tk: dict, window: int):
    """Detalle compacto con botones reales (cerrar, transferir, merge, abrir workspace)."""
    with st.container(border=True):
        a, act = st.columns([2.6, 2.4], vertical_alignment="center")
        prio = tk.get("priority") or "Medium"
        a.markdown(
            f"**{esc(tk['title'])}**<br>"
            f"{status_badge(L(tk['mode']))} {status_badge(L(tk['status']))} {prio_badge(prio)} "
            f"{src_badge(tk['is_sample'])}",
            unsafe_allow_html=True,
        )
        with act:
            x, y, z = st.columns(3)
            if tk["status"] != "Done" and x.button("Cerrar", key=f"tkdet_done_{tk['id']}", type="primary"):
                mark_task_done(tk["id"]); st.rerun()
            if y.button("Transferir", key=f"tkdet_tr_{tk['id']}"):
                _tk_transfer_dialog(tk["id"])
            if z.button("Abrir workspace", key=f"tkdet_ws_{tk['id']}"):
                st.session_state["_set_nav"] = "Ticket Workspace"
                st.session_state["_set_sel_task"] = tk["id"]; st.rerun()
        st.markdown(task_due_html(tk["due_at"], tk["status"], window), unsafe_allow_html=True)
        st.markdown(
            f'<div class="muted">{esc(tk["id"])} · {esc(L(tk["task_type"]))} · '
            f'Responsable: {esc(tk["assignee"] or "—")} · '
            f'Creado: {esc(fdate(tk["created_at"]))} · '
            f'Programado: {esc(fdate(tk["scheduled_date"]))}</div>',
            unsafe_allow_html=True,
        )
        if tk["description"]:
            st.write(tk["description"])
        b1, b2 = st.columns(2)
        if tk["exception_id"]:
            b1.button(f"Abrir excepción {tk['exception_id']}", key=f"tkdet_exc_{tk['id']}",
                      on_click=goto, args=("Exceptions",),
                      kwargs={"sel_exception": tk["exception_id"], "exc_view": "detail"})
        if tk["shipment_id"]:
            b2.button(f"Abrir envío {tk['shipment_id']}", key=f"tkdet_ship_{tk['id']}",
                      on_click=goto, args=("Shipments",),
                      kwargs={"sel_shipment": tk["shipment_id"], "ship_view": "detail"})


def calendar_view(tasks: pd.DataFrame):
    t = today()
    cap = int(get_setting("daily_capacity"))
    month = st.session_state.setdefault("cal_month", t.replace(day=1))
    c = st.columns([1, 1, 1, 2])
    c[0].button("Mes anterior", key="cal_prev", on_click=shift_month, args=(-1,))
    c[1].button("Este mes", key="cal_now", on_click=lambda: st.session_state.update(cal_month=t.replace(day=1)))
    c[2].button("Mes siguiente", key="cal_next", on_click=shift_month, args=(1,))
    st.session_state.setdefault("cal_who", "All")
    who = c[3].selectbox("Calendario de", ["All", UNASSIGNED] + team(), format_func=L, key="cal_who")
    df = tasks if who == "All" else tasks[tasks.assignee == who]
    threshold = cap * (len(team()) if who == "All" else 1)

    by_day: dict = {}
    for r in df.itertuples():
        d = by_day.setdefault(r.scheduled_date, {"assigned": 0, "scheduled": 0, "done": 0})
        if r.status == "Done":
            d["done"] += 1
        elif r.assignee and r.assignee != UNASSIGNED:
            d["assigned"] += 1
        else:
            d["scheduled"] += 1

    st.markdown(f"#### {MESES[month.month - 1].capitalize()} {month.year}")
    st.markdown('<div class="muted">Toca un día para crear una tarea con esa fecha ya rellenada.</div>',
                unsafe_allow_html=True)
    over_days = free_days = open_total = done_total = 0
    head = st.columns(7)
    for i, name in enumerate(DIAS):
        head[i].markdown(f"**{name}**")
    clicked = None
    with st.container(key="cal_grid"):
        for week in calendar.monthcalendar(month.year, month.month):
            cols = st.columns(7)
            for i, day in enumerate(week):
                if day == 0:
                    continue
                date = dt.date(month.year, month.month, day)
                d = by_day.get(date.isoformat(), {"assigned": 0, "scheduled": 0, "done": 0})
                load = d["assigned"] + d["scheduled"]
                open_total, done_total = open_total + load, done_total + d["done"]
                bar, note = "", ""
                if i >= 5:
                    note = '<span class="muted">Fin de semana</span>'
                elif load == 0:
                    note = '<span class="muted">Libre</span>'
                    free_days += 1 if date >= t else 0
                elif load >= threshold:
                    bar, note = "var(--ops-red)", badge("Sobrecargado", RED)
                    over_days += 1
                elif load >= max(1, round(threshold * 0.75)):
                    bar, note = "var(--ops-yellow)", badge("Casi lleno", YELLOW)
                chips = "".join(f'<span class="chip" style="background:{col}">{lab}: {n}</span>' if n else ""
                                for n, lab, col in [(d["assigned"], "Asignadas", BLUE),
                                                    (d["scheduled"], "Programadas", PURPLE),
                                                    (d["done"], "Hechas", GREEN)])
                with cols[i]:
                    with st.container(border=True):
                        label = f"{day} (hoy)" if date == t else str(day)
                        if st.button(label, key=f"cal_{date.isoformat()}",
                                     help=f"Crear tarea para el {fdate_long(date)}"):
                            clicked = date
                        bar_html = f'<div class="cal-bar" style="background:{bar}"></div>' if bar else ""
                        st.markdown(f'{bar_html}{chips}<div class="cal-note">{note}</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="legend"><span>{status_badge("Asignadas")} abiertas con responsable</span>'
                f'<span>{status_badge("Programadas")} abiertas, aún sin responsable</span>'
                f'<span>{status_badge("Hechas")} completadas</span>'
                f'<span class="muted">Capacidad: {threshold} tareas abiertas por día hábil.</span></div>',
                unsafe_allow_html=True)
    m = st.columns(4)
    m[0].metric("Tareas abiertas en el mes", open_total)
    m[1].metric("Completadas en el mes", done_total)
    m[2].metric("Días sobrecargados", over_days)
    m[3].metric("Días hábiles libres por delante", free_days)
    if clicked:
        open_dialog(f"Nueva tarea para el {clicked.day} de {MESES[clicked.month - 1]}", tarea_dia_body,
                    clicked.isoformat())


# ---------------------------------------------------------------------------
# Página: Analítica (Knowledge Base)
# ---------------------------------------------------------------------------
BASIS_SCALE = alt.Scale(domain=[B_ON, B_LATE, B_POT, B_PEND], range=[GREEN, RED, YELLOW, GRAY])


def page_analytics():
    """Knowledge Base: analítica operativa con el lenguaje visual de la referencia."""
    sh = df_shipments()
    h_title, h_actions = st.columns([4, 3], vertical_alignment="center")
    h_title.markdown('<div class="page-title">Knowledge Base</div>'
                     '<div class="page-sub">Analítica y documentación operativa</div>',
                     unsafe_allow_html=True)
    with h_actions:
        with st.container(horizontal=True, horizontal_alignment="right", gap="xsmall"):
            with st.popover("⋯", key="kb_more"):
                st.button("Ver todos los envíos", key="kb_all_ships", use_container_width=True,
                          on_click=goto, args=("Shipments",), kwargs={"ship_view": "all"})
            st.button("Nuevo envío", key="kb_new_ship", type="primary",
                      on_click=goto, args=("Shipments",), kwargs={"ship_view": "new"})

    if sh.empty:
        empty_state("Aún no hay envíos para analizar.", "Crea un envío con fechas planificadas.",
                    ("an_new", "Crear envío", goto, ("Shipments",), {"ship_view": "new"}))
        return

    with st.spinner("Calculando analítica..."):
        ms = milestones()
        stage_df, over_rows = [], []
        for r in sh.to_dict("records"):
            rows = stage_rows(r, ms.get(r["id"], {}))
            stage_df += rows
            d, basis = overall_delay(rows)
            over_rows.append({"Envío": r["id"], "Retraso global (días)": d, "Base": basis,
                              "Cliente": r["customer"]})
        stage_df, over_df = pd.DataFrame(stage_df), pd.DataFrame(over_rows)
        disp = stage_df.rename(columns={"Shipment": "Envío", "Planned": "Planificado",
                                        "Actual": "Real", "End": "Fin",
                                        "Delay (days)": "Retraso (días)",
                                        "Variance (days)": "Variación (días)", "Basis": "Base"})
        disp["Etapa"] = disp["Stage"].map(L)
        disp = disp.drop(columns=["Stage"])

    delayed = over_df[over_df["Retraso global (días)"] > 0]
    worst = disp.groupby("Etapa")["Retraso (días)"].mean().sort_values(ascending=False)

    c = st.columns(4)
    kpi(c[0], fnum(len(over_df)), "Envíos monitoreados", BLUE, "En el tablero", "▦")
    kpi(c[1], fnum(len(delayed)), "Envíos con retraso", RED, "Con al menos un día de atraso", "▲")
    kpi(c[2], f"{delayed['Retraso global (días)'].mean():.1f} d" if len(delayed) else "0 d",
        "Retraso promedio", YELLOW, "Solo envíos con retraso", "◷")
    kpi(c[3], worst.index[0] if worst.iloc[0] > 0 else "Ninguna", "Etapa con más retraso",
        PURPLE, "Mayor promedio por etapa", "◆")

    st.markdown("")

    labels = {r.id: f"{r.id} | {r.customer}" for r in sh.itertuples()}
    with st.container(border=True):
        st.markdown('<div class="dash-card-title">Línea de tiempo planificada vs real</div>',
                    unsafe_allow_html=True)
        sid = pick("an_ship", list(sh.id), "Envío", labels.get)
        d = disp[disp["Envío"] == sid]
        order = [L(x) for x in ["Picked Up", "In Transit", "Delivered"]]
        tip = [alt.Tooltip("Etapa:N"), alt.Tooltip("Planificado:T", format="%d/%m/%Y"),
               alt.Tooltip("Real:T", format="%d/%m/%Y"), alt.Tooltip("Retraso (días):Q"),
               alt.Tooltip("Base:N")]
        base = alt.Chart(d).encode(y=alt.Y("Etapa:N", sort=order, title=None))
        color = alt.Color("Base:N", scale=BASIS_SCALE, legend=alt.Legend(orient="bottom", title=None))
        rule = base.mark_rule(strokeWidth=5).encode(
            x=alt.X("Planificado:T", title="Fecha", axis=alt.Axis(format="%d/%m/%Y")),
            x2="Fin:T", color=color)
        planned = base.mark_point(shape="diamond", size=190, filled=False, strokeWidth=3,
                                  color="#667085").encode(x="Planificado:T", tooltip=tip)
        actual = base.mark_circle(size=210).encode(x="Fin:T", color=color, tooltip=tip)
        today_rule = alt.Chart(pd.DataFrame({"d": [pd.Timestamp(today())]})).mark_rule(
            strokeDash=[5, 4], color="#667085").encode(x="d:T")
        show_chart((rule + planned + actual + today_rule).properties(height=240))
        od = over_df[over_df["Envío"] == sid].iloc[0]
        st.markdown(f'<div class="muted">Retraso global del envío: '
                    f'<b>{od["Retraso global (días)"]} días</b> ({esc(od["Base"])}).</div>',
                    unsafe_allow_html=True)

    left, right = st.columns([1.6, 1])
    with left:
        with st.container(border=True):
            st.markdown('<div class="dash-card-title">Retrasos por etapa</div>',
                        unsafe_allow_html=True)
            sbar = alt.Chart(disp).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
                x=alt.X("Envío:N", title=None), xOffset="Etapa:N",
                y=alt.Y("Retraso (días):Q", title="Retraso (días)"),
                color=alt.Color("Etapa:N", sort=order,
                                legend=alt.Legend(orient="bottom", title=None)),
                tooltip=["Envío", "Etapa", "Retraso (días)", "Base"]).properties(height=280)
            show_chart(sbar)
    with right:
        with st.container(border=True):
            st.markdown('<div class="dash-card-title">Retrasos globales por envío</div>',
                        unsafe_allow_html=True)
            obar = alt.Chart(over_df).mark_bar(cornerRadiusTopRight=4).encode(
                y=alt.Y("Envío:N", sort="-x", title=None),
                x=alt.X("Retraso global (días):Q", title="Días"),
                color=alt.Color("Base:N", legend=alt.Legend(orient="bottom", title=None)),
                tooltip=["Envío", "Cliente", "Retraso global (días)", "Base"]).properties(height=280)
            show_chart(obar)

    with st.expander("Tabla de cálculo"):
        t_df = disp.copy()
        for col in ["Planificado", "Real", "Fin"]:
            t_df[col] = t_df[col].map(fdate)
        show_df(t_df.drop(columns=["Fin"]))


def page_settings():
    page_header("Configuración", "Preferencias del equipo y datos")
    fs = Slots()
    with st.container(border=True):
        with st.form("settings_form"):
            members = field(fs, "members", None, "text_input", "Miembros y equipos (separados por coma)",
                            value=get_setting("team_members"))
            c1, c2 = st.columns(2)
            risk = c1.number_input("Ventana de riesgo (días)", min_value=0, max_value=30,
                                   value=int(get_setting("at_risk_days")),
                                   help="Las excepciones y tareas que vencen dentro de esta ventana se marcan en riesgo.")
            cap = c2.number_input("Capacidad diaria por miembro (tareas abiertas)", min_value=1, max_value=50,
                                  value=int(get_setting("daily_capacity")))
            ok = st.form_submit_button("Guardar configuración", type="primary")
            fs.end()
    if ok:
        names = [m.strip() for m in members.split(",") if m.strip()]
        if not fs.show([] if names else [("members", "Agrega al menos un miembro del equipo.")]):
            with saving():
                set_setting("team_members", ", ".join(names))
                set_setting("at_risk_days", int(risk))
                set_setting("daily_capacity", int(cap))
                current = st.session_state.get("current_user", get_setting("current_user"))
                if current not in names:
                    current = names[0]
                st.session_state["current_user"] = current
                set_setting("current_user", current)
            flash("Configuración guardada.")
            st.rerun()

    if st.session_state.get("auth_role") == "admin":
        st.subheader("Usuarios")
        usuarios = q("SELECT email, name, role, active FROM users ORDER BY created_at")
        show_df(pd.DataFrame({"Correo": usuarios.email, "Nombre": usuarios.name,
                              "Rol": usuarios.role.map({"admin": "Administrador",
                                                        "agent": "Operador"}),
                              "Activo": usuarios.active.map({1: "Sí", 0: "No"})}))
        with st.expander("Crear usuario"):
            with st.form("new_user"):
                c1, c2 = st.columns(2)
                u_email = c1.text_input("Correo")
                u_name = c2.text_input("Nombre")
                c3, c4 = st.columns(2)
                u_pwd = c3.text_input("Contraseña", type="password")
                u_role = c4.selectbox("Rol", ["agent", "admin"],
                                      format_func=lambda r: "Operador" if r == "agent"
                                      else "Administrador")
                crear = st.form_submit_button("Crear usuario", type="primary")
            if crear:
                if not u_email.strip() or not u_pwd.strip():
                    st.error("Correo y contraseña son obligatorios.", icon="⚠️")
                elif one("SELECT 1 AS x FROM users WHERE email=?", (u_email.strip().lower(),)):
                    st.error("Ese correo ya existe.", icon="⚠️")
                else:
                    create_user(u_email, u_name or u_email.split("@")[0], u_pwd, u_role)
                    flash("Usuario creado.")
                    st.rerun()

        st.subheader("Contactos")
        st.markdown('<div class="muted">WhatsApp solo se habilita con consentimiento explícito. '
                    'El envío sigue siendo simulado: aquí se define el canal, no la integración.</div>',
                    unsafe_allow_html=True)
        filas = contacts()
        if filas:
            show_df(pd.DataFrame({
                "Nombre": [f["name"] for f in filas],
                "Rol": [CONTACT_ROLE_ES.get(f["role"], f["role"] or "") for f in filas],
                "Teléfono": [(f.get("phone") or "—") for f in filas],
                "Verificado": ["Sí" if int(f.get("phone_verified") or 0) else "No" for f in filas],
                "WhatsApp": ["Sí" if contact_wa_ok(f) else "No" for f in filas],
                "Canal preferido": [CHANNEL_ES.get(str(f.get("preferred_channel") or ""), "TrazaData")
                                    for f in filas],
                "Consentimiento": [(f.get("consent_at") or "—") for f in filas],
            }))
            if st.button("Sincronizar con equipo y clientes", key="ct_sync"):
                nuevos = ensure_contacts_seed()
                flash(f"Contactos sincronizados: {nuevos} nuevos.")
                st.rerun()
            sel_ct = st.selectbox("Contacto a editar", [f["name"] for f in filas], key="ct_pick")
            ct = contact_for(sel_ct) or {}
            slug = _tw_slug(sel_ct)
            idx_pref = CHANNELS.index(ct["preferred_channel"]) \
                if ct.get("preferred_channel") in CHANNELS else 1
            with st.form(f"contact_form_{slug}"):
                c1, c2 = st.columns(2)
                tel = c1.text_input("Teléfono", value=ct.get("phone") or "", key=f"ct_phone_{slug}",
                                    placeholder="+57 300 000 0000")
                pref = c2.selectbox("Canal preferido", CHANNELS, index=idx_pref,
                                    format_func=lambda x: CHANNEL_ES[x], key=f"ct_pref_{slug}")
                c3, c4 = st.columns(2)
                wa = c3.checkbox("Autorizó WhatsApp", value=contact_wa_ok(ct), key=f"ct_wa_{slug}")
                ver = c4.checkbox("Teléfono verificado",
                                  value=bool(int(ct.get("phone_verified") or 0)),
                                  key=f"ct_ver_{slug}")
                guardar = st.form_submit_button("Guardar contacto", type="primary")
            if guardar:
                save_contact(sel_ct, tel, wa, pref, ver)
                flash(f"Contacto {sel_ct} actualizado.")
                st.rerun()
            b1, b2 = st.columns([1, 2.2], vertical_alignment="center")
            if b1.button("Registrar consentimiento", key="ct_consent"):
                set_contact_consent(sel_ct, "manual")
                flash(f"Consentimiento registrado para {sel_ct}.")
                st.rerun()
            b2.markdown('<div class="muted" style="font-size:.8rem">El consentimiento solo queda '
                        'fechado (origen «manual»); para habilitar WhatsApp marca «Autorizó '
                        'WhatsApp» y guarda.</div>', unsafe_allow_html=True)
        else:
            st.info("No hay contactos todavía.")
            if st.button("Crear contactos desde el equipo y los clientes", key="ct_sync"):
                nuevos = ensure_contacts_seed()
                flash(f"Contactos sincronizados: {nuevos} nuevos.")
                st.rerun()

    st.subheader("Datos de ejemplo")
    st.markdown('<div class="muted">Los registros marcados como EJEMPLO son datos de demostración. '
                'Los que ingreses tú aparecen como Usuario.</div>', unsafe_allow_html=True)
    if has_sample():
        with st.container(key="danger_remove_sample"):
            if st.button("Quitar datos de ejemplo", key="btn_remove_sample"):
                open_dialog("Confirmar: quitar datos de ejemplo", confirmar_quitar_ejemplo_body, width="small")
    else:
        if st.button("Cargar datos de ejemplo", key="btn_load_sample"):
            try:
                with saving():
                    seed_sample_data()
                flash("Datos de ejemplo cargados.")
            except sqlite3.IntegrityError:
                flash("No se pudieron cargar los datos de ejemplo porque algunos IDs o códigos ya están en uso.", "error")
            st.rerun()

    with st.expander("Opciones avanzadas: base de datos"):
        st.markdown(f'<div class="muted">Archivo SQLite: {esc(DB_PATH)}</div>', unsafe_allow_html=True)
        counts = {t: one(f"SELECT COUNT(*) AS n FROM {t}")["n"] for t in
                  ["products", "batches", "shipments", "events", "exceptions", "tasks", "notes"]}
        show_df(pd.DataFrame({"Tabla": list(counts), "Filas": list(counts.values())}))


# ---------------------------------------------------------------------------
# Página: Ticket Workspace (Step 1 - Shell only)
# ---------------------------------------------------------------------------
def _tw_initials(name: str) -> str:
    parts = [p for p in str(name or "").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


def _tw_slug(text: str) -> str:
    """Clave estable y segura para widgets dependientes del destino elegido."""
    return hashlib.md5(str(text or "").encode("utf-8")).hexdigest()[:8]


def _tw_dest_label(name: str, dests: list[dict]) -> str:
    """Etiqueta del selector «Para»: nombre · rol · canal disponible."""
    if " · " in str(name or ""):
        return str(name)  # ya viene formateada: no la formatees dos veces
    c = next((d for d in dests if d["name"] == name), {})
    rol = "equipo" if c.get("role") == "team" else "cliente"
    return f"{name} · {rol} · {contact_channel_label(c)}"


def _tw_send(tid, channel, body, author, contact="", kind="text", ref_id=""):
    run("INSERT INTO messages(ticket_id,channel,direction,author,contact,body,kind,ref_id,created_at) "
        "VALUES(?,?,'out',?,?,?,?,?,?)",
        (tid, channel, author, contact, body.strip(), kind, ref_id,
         now().strftime("%Y-%m-%d %H:%M")))


def _tw_messages(tid):
    return q("SELECT * FROM messages WHERE ticket_id=? ORDER BY created_at, id", (tid,))


def _tw_audit(entity, entity_id, field, old, new, author):
    run("INSERT INTO audit(entity,entity_id,field,old,new,author,created_at) VALUES(?,?,?,?,?,?,?)",
        (entity, entity_id, field, str(old), str(new), author,
         now().strftime("%Y-%m-%d %H:%M")))


def _tw_order_rows(ship, n_lotes: int) -> str:
    return (
        f'<div class="tw-order-r"><span>Cliente</span><span>{esc(ship["customer"])}</span></div>'
        f'<div class="tw-order-r"><span>Destino</span><span>{esc(ship["destination"])}</span></div>'
        f'<div class="tw-order-r"><span>Entrega plan.</span>'
        f'<span>{fdate(ship["planned_delivery"])}</span></div>'
        f'<div class="tw-order-r"><span>Lotes</span><span>{n_lotes}</span></div>'
    )


@st.dialog("Nueva tarea desde el ticket", width="large")
def _tw_task_dialog(tid: str):
    tk = one("SELECT * FROM tasks WHERE id=?", (tid,))
    st.caption(f"Se vinculará al ticket {tid}"
               + (f" y al envío {tk['shipment_id']}" if tk["shipment_id"] else ""))
    task_form(f"tw_task_{tid}", exception_id=tk["exception_id"], shipment_id=tk["shipment_id"],
              parent_id=tid)


@st.dialog("Adjuntar envío al hilo", width="medium")
def _tw_attach_dialog(tid: str):
    ships = q("SELECT id, customer FROM shipments ORDER BY id DESC")
    if ships.empty:
        st.info("No hay envíos registrados.")
        return
    lab = {r.id: f"{r.id} | {r.customer}" for r in ships.itertuples()}
    sel = st.selectbox("Envío a adjuntar", list(ships.id), format_func=lab.get,
                       key=f"tw_att_pick_{tid}")
    if st.button("Adjuntar al hilo", type="primary", key=f"tw_att_ok_{tid}",
                 use_container_width=True):
        last = one("SELECT kind, ref_id FROM messages WHERE ticket_id=? ORDER BY id DESC LIMIT 1",
                   (tid,))
        if not (last and last["kind"] == "shipment" and last["ref_id"] == sel):
            _tw_send(tid, "internal", "Envío adjuntado al hilo.",
                     st.session_state.current_user, kind="shipment", ref_id=sel)
        st.rerun()


def _tw_transfer_dialog(tid: str):
    _tk_transfer_dialog(tid)


def _tw_merge_wrapper(tid: str):
    _tk_merge_dialog(tid)


def _tw_find_task(sel: str | None) -> dict | None:
    """Devuelve el ticket (task) seleccionado o el más reciente. None si no hay tareas."""
    if sel:
        t = one("SELECT * FROM tasks WHERE id=?", (sel,))
        if t:
            return t
    t = one("SELECT * FROM tasks ORDER BY created_at DESC, id DESC LIMIT 1")
    return t


def page_ticket_workspace():
    """Detalle del ticket: hilo multicanal, acciones rápidas y panel de contexto."""
    sel = st.session_state.get("sel_task")
    task = _tw_find_task(sel)
    if not task:
        st.info("No hay tickets para mostrar. Crea una tarea en **Ticket → Lista de tickets**.")
        return
    tid = task["id"]
    title = task["title"]
    window = int(get_setting("at_risk_days"))
    pins = st.session_state.setdefault("pinned_tickets", {})

    related_ship = one("SELECT * FROM shipments WHERE id=?", (task.get("shipment_id"),)) \
        if task.get("shipment_id") else None
    related_exc = one("SELECT * FROM exceptions WHERE id=?", (task.get("exception_id"),)) \
        if task.get("exception_id") else None
    batches = df_batches()
    ship_batches = batches[batches.shipment_id == task["shipment_id"]] if related_ship else pd.DataFrame()
    estado_ship = shipment_status(milestones().get(related_ship["id"], {})) if related_ship else ""

    # ---------------- Cabecera ----------------
    with st.container(border=True):
        h1, h2, h4 = st.columns([0.9, 5.0, 1.5], vertical_alignment="center")
        h1.button("← Volver", key=f"tw_back_{tid}", on_click=goto, args=("Tasks",),
                  use_container_width=True)
        h2.markdown(
            f'<span class="tw-id">{esc(tid)}</span> '
            f'<span class="tw-subject">{esc(title)}</span> '
            f'{prio_badge(task.get("priority") or "Medium")} '
            f'<span class="tw-star">★</span>', unsafe_allow_html=True)
        if task["status"] != "Done":
            if h4.button("Submit as Closed", key=f"tw_close_{tid}", type="primary",
                         use_container_width=True):
                mark_task_done(tid)
                _tw_audit("task", tid, "status", task["status"], "Done",
                          st.session_state.current_user)
                st.rerun()
        else:
            h4.markdown(status_badge(L(task["status"])), unsafe_allow_html=True)

    accion = st.session_state.pop("_tw_open", None)
    if accion == "merge":
        _tk_merge_dialog(tid)
    elif accion == "task":
        _tw_task_dialog(tid)
    elif accion == "attach":
        _tw_attach_dialog(tid)

    # ---------------- Pestañas ----------------
    active = st.segmented_control(
        "Vista", ["Conversation", "Task", "Activity Logs", "Notes"], default="Conversation",
        key=f"tw_tab_{tid}", label_visibility="collapsed") or "Conversation"

    left, right = st.columns([2.35, 1])

    # ---------------- Columna izquierda ----------------
    with left:
        if active == "Conversation":
            ms = milestones()
            msgs = _tw_messages(tid)
            notes = q("SELECT author, body, created_at FROM notes WHERE entity_type='task' "
                      "AND entity_id=? ORDER BY created_at, id", (tid,))
            hilo = []
            for n in notes.itertuples():
                hilo.append((n.created_at, "internal", n.author, n.body, "", "text", ""))
            for m in msgs.itertuples():
                hilo.append((m.created_at, m.channel, m.author, m.body, m.contact,
                             m.kind, m.ref_id))
            hilo.sort(key=lambda x: x[0])

            with st.container(key=f"tw_thread_{tid}"):
                bloques = [
                    f'<div class="tw-sys-row"><span class="tw-sys-ico">🎫</span>'
                    f'Ticket creado por <b>{esc(task["assignee"] or "Sistema")}</b> · '
                    f'{fdate(task["created_at"])}</div>'
                ]
                for ts, canal, autor, body, contacto, kind, ref in hilo:
                    if kind == "shipment":
                        shp = one("SELECT * FROM shipments WHERE id=?", (ref,))
                        if shp:
                            est = shipment_status(ms.get(ref, {}))
                            n_lotes = int(one("SELECT COUNT(*) AS n FROM shipment_batches "
                                              "WHERE shipment_id=?", (ref,))["n"])
                            bloques.append(
                                f'<div style="padding:10px 16px">'
                                f'<div class="tw-order"><div class="tw-order-h">'
                                f'<span>Envío {esc(ref)}</span>{status_badge(L(est))}</div>'
                                f'{_tw_order_rows(shp, n_lotes)}</div></div>')
                        continue
                    if kind == "system":
                        bloques.append(
                            f'<div class="tw-sys-row"><span class="tw-sys-ico">✅</span>'
                            f'<span>{esc(body)}</span>'
                            f'<span class="muted">· {esc(ts)}</span></div>')
                        continue
                    if canal == "whatsapp":
                        chip = '<span class="tw-chip wa">WhatsApp · simulado</span>'
                        to = f'<span>para {esc(contacto)}</span>' if contacto else ""
                        extra = ""
                    else:
                        chip = '<span class="tw-chip int">Nota interna</span>'
                        to = ""
                        extra = ""
                    bloques.append(
                        f'<div class="tw-msg{extra}"><div class="tw-av">'
                        f'{esc(_tw_initials(autor))}</div><div class="tw-msg-body">'
                        f'<div class="tw-meta"><b>{esc(autor or "Sistema")}</b>'
                        f'<span>·</span><span>{esc(ts)}</span>{chip}{to}</div>'
                        f'<div class="tw-text">{esc(body)}</div></div></div>')
                st.markdown("".join(bloques), unsafe_allow_html=True)

        elif active == "Activity Logs":
            with st.container(height=430, border=True):
                eventos = []
                eventos.append((task["created_at"], "🎫", f"Ticket {tid} creado"))
                for a in q("SELECT * FROM audit WHERE entity='task' AND entity_id=? "
                           "ORDER BY created_at, id", (tid,)).itertuples():
                    eventos.append((a.created_at, "✏️",
                                    f"{a.field}: {a.old} → {a.new} (por {a.author})"))
                if task.get("completed_at"):
                    eventos.append((task["completed_at"], "✅", "Ticket cerrado"))
                if related_exc:
                    eventos.append((related_exc["created_date"], "⚠️",
                                    f"Excepción {related_exc['id']} vinculada"))
                if related_ship:
                    eventos.append((related_ship["order_date"], "🔗",
                                    f"Envío {related_ship['id']} vinculado"))
                eventos.sort(key=lambda x: x[0])
                st.markdown(
                    '<div class="tw-thread">' + "".join(
                        f'<div class="tw-sys-row"><span class="tw-sys-ico">{ic}</span>'
                        f'<span>{esc(txt)}</span><span class="muted">· {esc(ts)}</span></div>'
                        for ts, ic, txt in eventos) + '</div>', unsafe_allow_html=True)

        elif active == "Task":
            with st.container(border=True):
                st.markdown(
                    f'<div class="tw-card"><span><b>{esc(title)}</b><br>'
                    f'<span style="color:var(--ops-muted-fg);font-size:.75rem">'
                    f'{esc(L(task["mode"]))} · {esc(L(task["status"]))} · '
                    f'{esc(L(task["task_type"]))}</span></span>'
                    f'<span>{status_badge(L(task["status"]))}</span></div>',
                    unsafe_allow_html=True)
                st.markdown(task_due_html(task["due_at"], task["status"], window),
                            unsafe_allow_html=True)
                if task.get("parent_id"):
                    st.markdown(f'<div class="muted">Origen: ticket {esc(task["parent_id"])}</div>',
                                unsafe_allow_html=True)
                if task["description"]:
                    st.write(task["description"])
                hijos = q("SELECT id, title, status FROM tasks WHERE parent_id=? ORDER BY id", (tid,))
                if not hijos.empty:
                    st.markdown(f'<div class="tw-sec-t" style="margin-top:12px">'
                                f'Subtareas ({len(hijos)})</div>', unsafe_allow_html=True)
                    for h in hijos.itertuples():
                        st.markdown(
                            f'<div class="tw-card"><span><b>{esc(h.id)}</b> {esc(h.title)}</span>'
                            f'<span>{status_badge(L(h.status))}</span></div>',
                            unsafe_allow_html=True)
        else:  # Notes
            with st.container(height=430, border=True):
                notes = q("SELECT author, body, created_at FROM notes WHERE entity_type='task' "
                          "AND entity_id=? ORDER BY created_at DESC", (tid,))
                if notes.empty:
                    st.markdown('<div class="tw-empty">Sin notas todavía.</div>',
                                unsafe_allow_html=True)
                for n in notes.itertuples():
                    st.markdown(
                        f'<div class="tw-card" style="flex-direction:column;align-items:flex-start;">'
                        f'<div style="font-weight:700;font-size:.8rem;">{esc(n.author)} · '
                        f'{esc(n.created_at)}</div><div style="font-size:.85rem;margin-top:4px;">'
                        f'{esc(n.body)}</div></div>', unsafe_allow_html=True)

        # ---------------- Composer ----------------
        if active in ("Conversation", "Notes"):
            if st.session_state.pop("_tw_clear", False):
                st.session_state[f"tw_body_{tid}"] = ""

            with st.container(key=f"tw_compose_{tid}"):
                dests = contact_options(related_ship["customer"] if related_ship else None)
                r1, r2 = st.columns([1.05, 1.5], vertical_alignment="center")
                dest = r2.selectbox("Para", [d["name"] for d in dests], key=f"tw_to_{tid}",
                                    label_visibility="collapsed",
                                    format_func=lambda n: _tw_dest_label(n, dests))
                ct = next((d for d in dests if d["name"] == dest), {})
                canal = r1.segmented_control(
                    "Canal", contact_channels(ct), default=contact_default_channel(ct),
                    key=f"tw_ch_{tid}_{_tw_slug(dest)}",
                    label_visibility="collapsed") or "TrazaData"
                chip = ('<span class="tw-chip wa">WhatsApp</span>'
                        if canal == "WhatsApp"
                        else '<span class="tw-chip tc">TrazaData</span>')
                pref = CHANNEL_ES.get(str(ct.get("preferred_channel") or ""), "TrazaData")
                st.markdown(
                    f'<div class="tw-sub" style="padding:0 0 6px 0">Canal: {chip}'
                    f' <span style="opacity:.7">·</span> destino: {esc(dest)}'
                    f' <span style="opacity:.7">·</span> preferido: {esc(pref)}</div>',
                    unsafe_allow_html=True)
                if not contact_wa_ok(ct):
                    st.markdown(
                        '<div class="tw-sub" style="padding:0 0 8px 0;color:var(--ops-red)">'
                        '🔒 WhatsApp deshabilitado: este contacto no autorizó WhatsApp. '
                        'Se puede registrar el consentimiento en Customer → Editar cliente.'
                        '</div>', unsafe_allow_html=True)
                body = st.text_area("Mensaje", key=f"tw_body_{tid}", height=54,
                                    label_visibility="collapsed",
                                    placeholder="Escribe un mensaje…")
                b1, b2 = st.columns([2.4, 1], vertical_alignment="center")
                enviar = b1.button("Enviar", type="primary", use_container_width=True,
                                   key=f"tw_send_{tid}")
                with b2.popover("Opciones", icon=":material/tune:", key=f"tw_ops_{tid}",
                                use_container_width=True):
                    st.button("Crear tarea", key=f"twm_task_{tid}", icon=":material/task_alt:",
                              use_container_width=True,
                              on_click=lambda: st.session_state.update(_tw_open="task"))
                    st.button("Fusionar con otro ticket", key=f"twm_merge_{tid}",
                              icon=":material/call_merge:", use_container_width=True,
                              on_click=lambda: st.session_state.update(_tw_open="merge"))
                    st.button("Adjuntar envío al hilo", key=f"twm_att_{tid}",
                              icon=":material/attach_file:", use_container_width=True,
                              on_click=lambda: st.session_state.update(_tw_open="attach"))
                    st.button("Quitar de fijados" if tid in pins else "Fijar en el sidebar",
                              key=f"twm_pin_{tid}", icon=":material/star:",
                              use_container_width=True,
                              on_click=_toggle_pin, args=(tid, title))

            if enviar:
                if not (body or "").strip():
                    st.error("Escribe algo antes de enviar.", icon="⚠️")
                elif canal == "WhatsApp" and not contact_wa_ok(ct):
                    st.error("Este contacto no autorizó WhatsApp. Envía por TrazaData o "
                             "registra el consentimiento en Customer → Editar cliente.",
                             icon="🔒")
                elif canal == "WhatsApp":
                    _tw_send(tid, "whatsapp", body, st.session_state.current_user, contact=dest)
                    st.session_state["_tw_clear"] = True
                    st.rerun()
                else:
                    add_note("task", tid, st.session_state.current_user, body)
                    st.session_state["_tw_clear"] = True
                    st.rerun()

    # ---------------- Panel derecho (secciones plegables) ----------------
    with right:
        with st.expander("Agent Assigned", expanded=True):
            st.markdown(
                f'<div class="tw-card"><span style="display:flex;align-items:center;gap:8px;">'
                f'<span class="tw-avatar-sm">{esc(_tw_initials(task["assignee"]))}</span>'
                f'{esc(task["assignee"] or "Sin asignar")}</span></div>',
                unsafe_allow_html=True)
            a1, a2 = st.columns(2)
            if a1.button("Transferir", key=f"tw_transfer_{tid}", use_container_width=True):
                _tk_transfer_dialog(tid)
            if a2.button("Crear tarea", key=f"tw_newtask_{tid}", use_container_width=True):
                _tw_task_dialog(tid)
            st.caption("El cliente solo recibe el canal WhatsApp; las notas internas "
                       "quedan para el equipo.")

        if related_ship:
            with st.expander("Envío", expanded=True):
                st.markdown(
                    f'<div class="tw-detail-row"><span>ID</span>'
                    f'<span><b>{esc(related_ship["id"])}</b></span></div>'
                    f'<div class="tw-detail-row"><span>Cliente</span>'
                    f'<span>{esc(related_ship["customer"])}</span></div>'
                    f'<div class="tw-detail-row"><span>Destino</span>'
                    f'<span>{esc(related_ship["destination"])}</span></div>'
                    f'<div class="tw-detail-row"><span>Lotes</span>'
                    f'<span>{len(ship_batches)}</span></div>', unsafe_allow_html=True)

        if related_exc:
            with st.expander("Excepción", expanded=True):
                st.markdown(
                    f'<div class="tw-detail-row"><span>ID</span>'
                    f'<span><b>{esc(related_exc["id"])}</b></span></div>'
                    f'<div class="tw-detail-row"><span>Tipo</span>'
                    f'<span>{esc(L(related_exc["exc_type"]))}</span></div>'
                    f'<div class="tw-detail-row"><span>Estado</span>'
                    f'<span>{status_badge(L(related_exc["status"]))}</span></div>',
                    unsafe_allow_html=True)

        with st.expander("Ticket Details", expanded=True):
            st.markdown(
                f'<div class="tw-detail-row"><span>Type</span>'
                f'<span>{esc(L(task["task_type"]))}</span></div>'
                f'<div class="tw-detail-row"><span>Mode</span>'
                f'<span>{esc(L(task["mode"]))}</span></div>'
                f'<div class="tw-detail-row"><span>Status</span>'
                f'<span>{status_badge(L(task["status"]))}</span></div>'
                f'<div class="tw-detail-row"><span>Due</span>'
                f'<span>{esc(fdate(task["due_at"]))}</span></div>', unsafe_allow_html=True)
            st.markdown(task_due_html(task["due_at"], task["status"], window),
                        unsafe_allow_html=True)


def _cust_days_ago(last):
    """'hace 3 d' a partir de una fecha ISO; '-' si no hay dato."""
    d = parse_date(last) if isinstance(last, str) and last else None
    if not d:
        return "-"
    n = (today() - d).days
    return "hoy" if n <= 0 else f"hace {n} d"


def _cust_tag_pill(tag: str) -> str:
    bg, fg = {"Frecuente": ("#DCE7FE", "#1D3A8A"), "Con vencidos": ("#FEE4E2", "#912018"),
              "Sin tickets": ("#EAECF0", "#344054")}.get(tag, ("#EAECF0", "#344054"))
    return f'<span class="dt-tag" style="background:{bg};color:{fg}">{esc(tag)}</span>'


# Columnas del directorio (estilo referencia). (clave, etiqueta, ancho relativo)
CUST_COLS = [
    ("name", "Nombre", 1.90),
    ("email", "Email", 1.65),
    ("phone", "Teléfono", 1.05),
    ("since", "Fecha de alta", 1.05),
    ("org", "Organización", 1.30),
    ("tags", "Etiquetas", 1.10),
    ("total", "Tickets", 0.72),
    ("open", "Abiertos", 0.78),
    ("overdue", "Vencidos", 0.80),
    ("last", "Última act.", 1.05),
]
CUST_LABELS = {k: lb for k, lb, _ in CUST_COLS}


def _cust_org_of(r: dict) -> str:
    """Organización visible: la guardada o «Antillana» para el equipo interno."""
    return (r.get("org") or "").strip() or ("Antillana" if r.get("role") == "team" else "")


def _cust_muted(value) -> str:
    v = str(value or "").strip()
    return esc(v) if v else '<span style="color:var(--ops-muted-fg)">—</span>'


def _cust_cell(col, key: str, r: dict):
    """Pinta una celda del directorio según la columna elegida."""
    if key == "name":
        col.markdown(
            f'<span class="dt-name"><span class="dt-av">{esc(_initials(L(r["name"])))}</span>'
            f'<span class="dt-cell">{esc(L(r["name"]))}</span></span>', unsafe_allow_html=True)
    elif key in ("email", "phone"):
        col.markdown(f'<div class="dt-cell">{_cust_muted(r.get(key))}</div>',
                     unsafe_allow_html=True)
    elif key == "since":
        col.markdown(
            f'<div class="dt-cell">{_cust_muted(fdate(r.get("since")) if r.get("since") else "")}</div>',
            unsafe_allow_html=True)
    elif key == "org":
        org = _cust_org_of(r)
        if not org:
            col.markdown('<div class="dt-cell" style="color:var(--ops-muted-fg)">—</div>',
                         unsafe_allow_html=True)
        else:
            bg, fg = (("#ECFDF3", "#039855") if r.get("role") == "team"
                      else ("#DCE7FE", "#1D3A8A"))
            col.markdown(
                f'<span class="dt-org"><span class="dt-org-ico" style="background:{bg};'
                f'color:{fg}">{esc(org[0].upper())}</span>'
                f'<span class="dt-cell">{esc(org)}</span></span>', unsafe_allow_html=True)
    elif key == "tags":
        tags_html = "".join(_cust_tag_pill(t) for t in r["tags"]) or \
            '<span class="dt-cell" style="color:var(--ops-muted-fg)">—</span>'
        col.markdown(f'<span class="dt-tags">{tags_html}</span>', unsafe_allow_html=True)
    elif key == "overdue":
        color = "var(--ops-red)" if r["overdue"] else "var(--ops-text)"
        col.markdown(f'<div class="dt-cell" style="color:{color}">{r["overdue"]}</div>',
                     unsafe_allow_html=True)
    elif key == "last":
        col.markdown(f'<div class="dt-cell">{esc(_cust_days_ago(r["last"]))}</div>',
                     unsafe_allow_html=True)
    else:  # total / open
        col.markdown(f'<div class="dt-cell">{r[key]}</div>', unsafe_allow_html=True)


def _cust_csv(rows: list[dict]) -> str:
    """CSV de los clientes seleccionados (BOM para que Excel respete los acentos)."""
    head = ["Nombre", "Email", "Teléfono", "Organización", "Rol", "Tickets", "Abiertos",
            "Vencidos", "Última actualización"]
    out = [",".join(head)]
    for r in rows:
        vals = [r["name"], r["email"], r["phone"], _cust_org_of(r),
                CONTACT_ROLE_ES.get(r["role"], r["role"]), r["total"], r["open"],
                r["overdue"], _cust_days_ago(r["last"])]
        out.append(",".join('"' + str(v).replace('"', '""') + '"' for v in vals))
    return "\ufeff" + "\n".join(out)


def _cust_org_view(rows: list[dict]):
    """Vista agrupada por organización (pestaña «Organización»)."""
    grupos: dict[str, list[dict]] = {}
    for r in rows:
        grupos.setdefault(_cust_org_of(r) or "Sin organización", []).append(r)
    for org, rs in sorted(grupos.items(), key=lambda kv: (-len(kv[1]), kv[0].lower())):
        tickets = sum(r["total"] for r in rs)
        vencidos = sum(r["overdue"] for r in rs)
        nombres = " · ".join(esc(L(r["name"])) for r in rs[:8])
        if len(rs) > 8:
            nombres += f" · +{len(rs) - 8}"
        st.markdown(
            f'<div class="cust-org-card"><div class="cust-org-h">'
            f'<span class="dt-org-ico" style="background:#ECFDF3;color:#039855">'
            f'{esc(org[0].upper())}</span>{esc(org)}</div>'
            f'<div class="cust-org-sub">{len(rs)} cliente(s) · {tickets} ticket(s) · '
            f'{vencidos} vencido(s)</div>'
            f'<div class="cust-org-sub" style="margin-top:6px">{nombres}</div></div>',
            unsafe_allow_html=True)


@st.dialog("Asignar ticket", width="large",
           on_dismiss=lambda: st.session_state.pop("cust_assign", None))
def _cust_assign_dialog(name: str):
    st.caption(f"El ticket se crea con **{L(name)}** como responsable.")
    task_form(f"cust_assign_{_tw_slug(name)}", assignee_default=name,
              on_created=lambda tid: st.session_state.pop("cust_assign", None))


@st.dialog("Nuevo cliente", width="medium",
           on_dismiss=lambda: st.session_state.pop("cust_new_open", None))
def _cust_new_dialog():
    st.caption("El cliente queda en el directorio y puede recibir tickets. El teléfono solo se "
               "guarda con autorización de WhatsApp.")
    wa = st.checkbox("Autorizó WhatsApp", key="cust_new_wa",
                     help="Marca esta casilla para poder guardar el teléfono.")
    with st.form("cust_new_form"):
        nombre = st.text_input("Nombre *", placeholder="Gulf Markets LLC")
        c1, c2 = st.columns(2)
        email = c1.text_input("Email", placeholder="compras@cliente.com")
        tel = c2.text_input("Teléfono", placeholder="+57 300 000 0000", disabled=not wa,
                            help=None if wa else "Requiere autorización de WhatsApp.")
        c3, c4 = st.columns(2)
        org = c3.text_input("Organización")
        rol = c4.selectbox("Rol", CONTACT_ROLES, index=0,
                           format_func=lambda x: CONTACT_ROLE_ES[x])
        crear = st.form_submit_button("Crear cliente", type="primary", use_container_width=True)
    if crear:
        tel_val = (tel or "").strip() if wa else ""
        if wa and not tel_val:
            st.error("Agrega el teléfono para habilitar WhatsApp.", icon="⚠️")
            return
        err = create_contact(nombre, rol, email, tel_val, org)
        if err:
            st.error(err, icon="⚠️")
        else:
            if wa:
                set_contact_consent(nombre, "manual")
                save_contact(nombre, tel_val, True, "whatsapp", False)
            st.session_state.pop("cust_new_open", None)
            flash(f"Cliente «{(nombre or '').strip()}» creado.")
            st.rerun()


@st.dialog("Editar cliente", width="medium",
           on_dismiss=lambda: st.session_state.pop("cust_edit", None))
def _cust_edit_dialog(name: str):
    c = contact_for(name) or {}
    slug = _tw_slug(name)
    st.caption(f"Datos de {L(name)}. El nombre es la clave del directorio y no se puede "
               "cambiar aquí.")
    cons = (c.get("consent_at") or "").strip()
    # Fuera del formulario: al marcarlo se habilita el teléfono en el mismo diálogo.
    wa = st.checkbox("Autorizó WhatsApp", value=contact_wa_ok(c), key=f"cust_wa_{slug}",
                     help="Sin esta autorización no se puede agregar ni editar el teléfono.")
    with st.form(f"cust_edit_form_{slug}"):
        c1, c2 = st.columns(2)
        email = c1.text_input("Email", value=c.get("email") or "", key=f"cust_em_{slug}")
        tel = c2.text_input("Teléfono", value=c.get("phone") or "", key=f"cust_tel_{slug}",
                            disabled=not wa,
                            help=None if wa else "Requiere autorización de WhatsApp.")
        c3, c4 = st.columns(2)
        org = c3.text_input("Organización", value=c.get("organization") or "",
                            key=f"cust_org_{slug}")
        rol_def = CONTACT_ROLES.index(c["role"]) if c.get("role") in CONTACT_ROLES else 0
        rol = c4.selectbox("Rol", CONTACT_ROLES, index=rol_def,
                           format_func=lambda x: CONTACT_ROLE_ES[x], key=f"cust_rol_{slug}")
        w1, w2 = st.columns(2)
        ver = w1.checkbox("Teléfono verificado",
                          value=bool(int(c.get("phone_verified") or 0)), key=f"cust_ver_{slug}",
                          disabled=not wa)
        pref_def = CHANNELS.index(c["preferred_channel"]) \
            if c.get("preferred_channel") in CHANNELS else 1
        pref = w2.selectbox("Canal preferido", CHANNELS, index=pref_def,
                            format_func=lambda x: CHANNEL_ES[x], key=f"cust_pref_{slug}")
        canales_lbl = " · ".join(["TrazaData"] + (["WhatsApp"] if wa else []))
        st.caption(f"Canal de comunicación: {canales_lbl} · consentimiento: "
                   f"{cons or 'sin registrar'} (origen {c.get('consent_source') or '—'}). "
                   "Al activar WhatsApp se registra con la fecha de hoy; al desactivarlo se "
                   "revoca.")
        guardar = st.form_submit_button("Guardar cambios", type="primary",
                                        use_container_width=True)
    if guardar:
        tel_val = (tel or "").strip() if wa else (c.get("phone") or "").strip()
        if wa and not tel_val:
            st.error("Agrega el teléfono para habilitar WhatsApp.", icon="⚠️")
            return
        upsert_contact_profile(name, email, tel_val, org, rol)
        save_contact(name, tel_val, wa, pref, ver)
        if wa and not cons:
            set_contact_consent(name, "manual")
        elif not wa and cons:
            run("UPDATE contacts SET consent_at='', consent_source='' WHERE name=?", (name,))
        st.session_state.pop("cust_edit", None)
        flash(f"Cliente «{name}» actualizado.")
        st.rerun()


def page_customers():
    """Directorio de clientes y equipo al estilo de la referencia (Fikri)."""
    tasks = q("SELECT * FROM tasks")
    if st.session_state.get("cust_detail"):
        st.session_state.pop("cust_table_sel", None)
        _cust_detail(st.session_state["cust_detail"], tasks)
        return

    if st.session_state.get("cust_new_open"):
        _cust_new_dialog()
    _editar = st.session_state.get("cust_edit")
    if _editar:
        _cust_edit_dialog(_editar)
    _asignar = st.session_state.get("cust_assign")
    if _asignar:
        _cust_assign_dialog(_asignar)

    is_admin = st.session_state.get("auth_role") == "admin"
    favs = cust_favorites()
    ct_by_name = {c["name"]: c for c in contacts()}
    names = sorted((set(tasks.assignee.dropna()) | set(team()) | set(ct_by_name))
                   - {UNASSIGNED, ""})
    total_names = len(names)
    rows = []
    for n in names:
        r = _cust_row(n, tasks)
        c = ct_by_name.get(n, {})
        r.update({"email": c.get("email") or "", "phone": c.get("phone") or "",
                  "org": c.get("organization") or "", "role": c.get("role") or "client",
                  "since": c.get("created_at") or r["first"] or "",
                  "favorite": n in favs})
        rows.append(r)
    all_rows = list(rows)

    # --- Filtros ---
    text = (st.session_state.get("cust_search") or "").strip().lower()
    tag_f = st.session_state.get("cust_tags") or []
    org_f = st.session_state.get("cust_orgs") or []
    rol_f = st.session_state.get("cust_role") or "Todos"
    if text:
        rows = [r for r in rows
                if text in L(r["name"]).lower() or text in (r["email"] or "").lower()
                or text in _cust_org_of(r).lower()]
    if tag_f:
        rows = [r for r in rows if any(tg in r["tags"] for tg in tag_f)]
    if org_f:
        rows = [r for r in rows if _cust_org_of(r) in org_f]
    if rol_f == "Clientes":
        rows = [r for r in rows if r["role"] != "team"]
    elif rol_f == "Equipo":
        rows = [r for r in rows if r["role"] == "team"]
    orden = st.session_state.get("cust_sort") or "Nombre"
    if orden == "Fecha de alta":
        rows.sort(key=lambda r: str(r["since"] or ""), reverse=True)
    elif orden == "Última actualización":
        rows.sort(key=lambda r: str(r["last"] or ""), reverse=True)
    elif orden == "Tickets":
        rows.sort(key=lambda r: -r["total"])
    else:
        rows.sort(key=lambda r: L(r["name"]).lower())
    # Los favoritos van siempre primero (sort estable: conserva el orden elegido).
    rows.sort(key=lambda r: 0 if r["favorite"] else 1)

    # --- Cabecera ---
    h_title, h_actions = st.columns([4, 3], vertical_alignment="center")
    h_title.markdown(
        f'<div class="page-title">Customer</div>'
        f'<div class="page-sub">{len(rows)} cliente(s)</div>', unsafe_allow_html=True)
    with h_actions:
        with st.container(horizontal=True, horizontal_alignment="right", gap="xsmall"):
            with st.popover("⋯", key="cust_more"):
                st.button("Ver envíos", key="cust_ships", use_container_width=True,
                          on_click=goto, args=("Shipments",))
                st.download_button("Exportar listado (CSV)", data=_cust_csv(all_rows).encode("utf-8"),
                                   file_name="clientes.csv", mime="text/csv",
                                   key="cust_csv_all", use_container_width=True)
            if is_admin:
                st.button("+ Nuevo cliente", key="cust_new", type="primary",
                          icon=":material/add:",
                          on_click=lambda: st.session_state.update(cust_new_open=True))

    # --- Barra de filtros (referencia) ---
    with st.container(key="cust_bar"):
        c_search, c_org, c_tags, c_rol, c_cols, c_sort = st.columns(
            [2.9, 1.15, 1.05, 0.9, 1.1, 1.15], vertical_alignment="center", gap="small")
        c_search.text_input("Buscar", placeholder="Buscar cliente o email…",
                            label_visibility="collapsed", key="cust_search")
        orgs = sorted({_cust_org_of(r) for r in all_rows} - {""})
        with c_org.popover("Organización", use_container_width=True):
            st.multiselect("Organización", orgs, key="cust_orgs",
                           label_visibility="collapsed", placeholder="Todas")
        with c_tags.popover("Etiquetas", use_container_width=True):
            st.multiselect("Etiquetas", ["Frecuente", "Con vencidos", "Sin tickets"],
                           key="cust_tags", label_visibility="collapsed", placeholder="Todas")
        with c_rol.popover("Rol", use_container_width=True):
            st.selectbox("Rol", ["Todos", "Clientes", "Equipo"], key="cust_role",
                         label_visibility="collapsed")
        with c_cols.popover("Columnas", use_container_width=True):
            st.multiselect("Columnas visibles", list(CUST_LABELS), key="cust_cols",
                           default=list(CUST_LABELS), format_func=CUST_LABELS.get,
                           label_visibility="collapsed")
        with c_sort.popover("Ordenar", use_container_width=True):
            st.selectbox("Ordenar por", ["Nombre", "Fecha de alta", "Última actualización",
                                         "Tickets"], key="cust_sort", label_visibility="collapsed")

    # --- Selección, exportación y vista ---
    sel = [r for r in rows if st.session_state.get(f"cust_chk_{r['name']}")]
    vis_keys = [k for k, _, _ in CUST_COLS
                if k in (st.session_state.get("cust_cols") or list(CUST_LABELS))] \
        or [k for k, _, _ in CUST_COLS]
    b_sel, b_csv, b_view = st.columns([2.6, 1.1, 1.7], vertical_alignment="center")
    if sel:
        b_sel.markdown(f'<div class="cust-bulk"><b>{len(sel)}</b> cliente(s) '
                       f'seleccionado(s)</div>', unsafe_allow_html=True)
        b_csv.download_button("Exportar CSV", data=_cust_csv(sel).encode("utf-8"),
                              file_name="clientes.csv", mime="text/csv", key="cust_csv_sel",
                              use_container_width=True)
    vista = b_view.segmented_control("Vista", ["Lista", "Organización"], default="Lista",
                                     key="cust_view", label_visibility="collapsed") or "Lista"

    if not rows:
        st.markdown('<div class="data-card"><div class="tk-empty">'
                    'No hay clientes con estos filtros.</div></div>', unsafe_allow_html=True)
        return

    if vista == "Organización":
        _cust_org_view(rows)
        n_org = len({_cust_org_of(r) or "Sin organización" for r in rows})
        st.markdown(f'<div class="tk-foot">{len(rows)} cliente(s) en {n_org} '
                    f'organización(es)</div>', unsafe_allow_html=True)
        return

    # --- Tabla ---
    widths = [0.30] + [w for k, _, w in CUST_COLS if k in vis_keys] + [0.34, 0.34]
    with st.container(key="cust_rows"):
        with st.container(key="cust_head"):
            hc = st.columns(widths, vertical_alignment="center", gap="small")
            for i, k in enumerate(vis_keys):
                hc[1 + i].markdown(f'<div class="dt-th">{CUST_LABELS[k]}</div>',
                                   unsafe_allow_html=True)
        for r in rows:
            name = r["name"]
            with st.container(key=f"cust_row_{name}"):
                c = st.columns(widths, vertical_alignment="center", gap="small")
                c[0].checkbox("Seleccionar", key=f"cust_chk_{name}", label_visibility="collapsed")
                for i, k in enumerate(vis_keys):
                    _cust_cell(c[1 + i], k, r)
                fav = r["favorite"]
                c[-2].button("★" if fav else "☆",
                             key=f"cust_star_{'on' if fav else 'off'}_{name}",
                             help="Quitar de favoritos" if fav else "Marcar como favorito",
                             on_click=toggle_cust_favorite, args=(name,))
                with c[-1].popover("⋯", key=f"cust_act_{name}"):
                    st.button("Ver detalle", key=f"cust_open_{name}", use_container_width=True,
                              on_click=lambda n=name: st.session_state.update(cust_detail=n))
                    if is_admin:
                        st.button("Editar cliente", key=f"cust_edit_{name}",
                                  use_container_width=True,
                                  on_click=lambda n=name: st.session_state.update(cust_edit=n))
                    st.button("Asignar ticket", key=f"cust_tk_{name}", use_container_width=True,
                              on_click=lambda n=name: st.session_state.update(cust_assign=n))

    st.markdown(f'<div class="tk-foot">{len(rows)} de {total_names} cliente(s) · '
                f'{sum(1 for r in rows if r["overdue"])} con vencidos</div>',
                unsafe_allow_html=True)



import streamlit.components.v1 as components

PAGE_FUNCS = {
    "Resolution Hub": page_hub, 
    "Shipments": page_shipments, 
    "Batches & Products": page_batches,
    "Exceptions": page_exceptions, 
    "Tasks": page_tasks, 
    "Analytics": page_analytics,
    "Settings": page_settings,
    "Ticket Workspace": page_ticket_workspace,
    "Notification Feed": page_notification_feed,
    "Customer": page_customers,
}

# ===================== Customer (cliente = responsable de tareas) =====================
def _cust_row(name: str, tasks: pd.DataFrame) -> dict:
    t = tasks[tasks.assignee == name]
    open_t = t[t.status != "Done"]
    overdue = int((open_t.due_at < now().strftime("%Y-%m-%d %H:%M")).sum())
    done = t[t.status == "Done"]
    days = ((pd.to_datetime(done.completed_at, errors="coerce")
             - pd.to_datetime(done.created_at, errors="coerce")).dt.total_seconds() / 86400).dropna()
    created = [x for x in t.created_at if isinstance(x, str) and x]
    stamps = created + [x for x in t.completed_at if isinstance(x, str) and x]
    tags = []
    if len(t) >= 3:
        tags.append("Frecuente")
    if overdue:
        tags.append("Con vencidos")
    if t.empty:
        tags.append("Sin tickets")
    return {"name": name, "total": len(t), "open": len(open_t), "overdue": overdue,
            "first": min(created, default=None), "last": max(stamps, default=None),
            "avg_days": float(days.mean()) if len(days) else None,
            "sum_days": float(days.sum()) if len(days) else None,
            "tags": tags}


def _cust_days(x) -> str:
    return "-" if x is None else f"{x:.1f} d"


def _cust_avatar(name: str) -> str:
    return f'<div class="tw-msg-avatar">{esc(_tw_initials(L(name)))}</div>'


@st.dialog("Vista previa del cliente", width="large")
def _cust_preview(name: str):
    tasks = q("SELECT * FROM tasks")
    r = _cust_row(name, tasks)
    t = tasks[tasks.assignee == name]
    exc = df_exceptions()
    my_exc = exc[exc.assignee == name]
    h1, h2 = st.columns([0.7, 6], vertical_alignment="center")
    h1.markdown(_cust_avatar(name), unsafe_allow_html=True)
    h2.markdown(f"**{esc(L(name))}**" + (f" · {esc(', '.join(r['tags']))}" if r["tags"] else ""))
    m = st.columns(4)
    m[0].metric("Tickets", r["total"])
    m[1].metric("Vencidos", r["overdue"])
    m[2].metric("Tiempo medio", _cust_days(r["avg_days"]))
    m[3].metric("Tiempo total", _cust_days(r["sum_days"]))
    n_ship = int(t.shipment_id.dropna().nunique()) if not t.empty else 0
    st.markdown(
        f'<div class="tw-sec"><div class="tw-sec-h"><span class="tw-sec-t">Customer Details</span></div>'
        f'<div class="tw-detail-row"><span>Tickets abiertos</span><span>{r["open"]}</span></div>'
        f'<div class="tw-detail-row"><span>Excepciones abiertas</span>'
        f'<span>{int((my_exc.status != "Resolved").sum())}</span></div>'
        f'<div class="tw-detail-row"><span>Envíos relacionados</span><span>{n_ship}</span></div>'
        f'<div class="tw-detail-row"><span>Primer ticket</span><span>{esc(fdate(r["first"]))}</span></div>'
        f'<div class="tw-detail-row"><span>Última actualización</span><span>{esc(fdate(r["last"]))}</span></div>'
        f'</div>', unsafe_allow_html=True)
    st.markdown('<div class="tw-sec-t" style="margin-bottom:6px;">Ticket Activity</div>', unsafe_allow_html=True)
    recent = t.sort_values("created_at", ascending=False).head(5)
    if recent.empty:
        st.markdown('<div class="muted">Sin tickets.</div>', unsafe_allow_html=True)
    for x in recent.itertuples():
        st.markdown(f'<div class="tw-card"><span><b>{esc(x.id)}</b> {esc(x.title)}</span>'
                    f'<span>{status_badge(L(x.status))}</span></div>', unsafe_allow_html=True)
    if st.button("View Full Details", type="primary", key=f"cust_full_{name}"):
        st.session_state["cust_detail"] = name
        st.rerun()


def _cust_kpi(col, label: str, value):
    """Tarjeta KPI del detalle (etiqueta arriba, cifra grande), como la referencia."""
    col.markdown(f'<div class="cust-kpi"><div class="cust-kpi-l">{esc(label)}</div>'
                 f'<div class="cust-kpi-v">{esc(str(value))}</div></div>', unsafe_allow_html=True)


def _cust_activity(name: str, t: pd.DataFrame, my_exc: pd.DataFrame):
    """Pestaña Actividad: tickets, excepciones y notas del cliente en orden cronológico."""
    eventos = []
    for x in t.itertuples():
        if getattr(x, "created_at", None):
            eventos.append((x.created_at, "🎫", f"{x.id} creado · {x.title}"))
        if getattr(x, "completed_at", None):
            eventos.append((x.completed_at, "✅", f"{x.id} cerrado · {x.title}"))
    for x in my_exc.itertuples():
        eventos.append((x.created_date, "⚠️", f"{x.id} · {L(x.exc_type)}"))
        if getattr(x, "resolved_at", None):
            eventos.append((x.resolved_at, "✔️", f"{x.id} resuelta"))
    for n in q("SELECT author, body, created_at FROM notes WHERE entity_type='customer' "
               "AND entity_id=? ORDER BY created_at DESC LIMIT 20", (name,)).itertuples():
        eventos.append((n.created_at, "📝", f"Nota de {n.author}: {n.body[:90]}"))
    eventos.sort(key=lambda x: str(x[0] or ""), reverse=True)
    if not eventos:
        st.markdown('<div class="muted">Sin actividad todavía.</div>', unsafe_allow_html=True)
        return
    with st.container(height=380, border=True):
        st.markdown('<div class="tw-thread">' + "".join(
            f'<div class="tw-sys-row"><span class="tw-sys-ico">{ic}</span>'
            f'<span>{esc(txt)}</span><span class="muted">· {esc(ts)}</span></div>'
            for ts, ic, txt in eventos[:40]) + '</div>', unsafe_allow_html=True)


def _cust_detail(name: str, tasks: pd.DataFrame):
    """Ficha del cliente: datos a la izquierda y tickets a la derecha (referencia)."""
    r = _cust_row(name, tasks)
    t = (tasks[tasks.assignee == name].sort_values("created_at", ascending=False)
         .reset_index(drop=True))
    exc = df_exceptions()
    my_exc = exc[exc.assignee == name]
    c = contact_for(name) or {}
    org = ((c.get("organization") or "").strip()
           or ("Antillana" if c.get("role") == "team" else ""))
    # El perfil del contacto completa la fila de métricas (la usa el CSV y la cabecera).
    r.update({"email": c.get("email") or "", "phone": c.get("phone") or "",
              "org": c.get("organization") or "", "role": c.get("role") or "client",
              "since": c.get("created_at") or r["first"] or "", "favorite": False})
    is_admin = st.session_state.get("auth_role") == "admin"
    slug = _tw_slug(name)
    role_lbl = CONTACT_ROLE_ES.get(c.get("role") or "client", "Cliente")
    wa_lbl = contact_channels_label(c)
    desde = fdate(c.get("created_at")) if c.get("created_at") else fdate(r["first"])
    cons_txt = ((c.get("consent_at") or "").strip()
                + (f" · {c.get('consent_source')}" if c.get("consent_source") else "")) or "—"

    if st.session_state.get("cust_assign") == name:
        _cust_assign_dialog(name)

    # ---------------- Cabecera ----------------
    b1, b2, b3 = st.columns([1.0, 4.6, 2.4], vertical_alignment="center")
    if b1.button("← Volver", key="cust_back", use_container_width=True):
        st.session_state.pop("cust_detail", None)
        st.rerun()
    b2.markdown(
        f'<div class="cust-detail-h">{_cust_avatar(name)}'
        f'<span>{esc(L(name))}</span>'
        f'<span class="cust-chip">{esc(role_lbl)}</span>'
        f'<span class="cust-chip">{esc(org or "Sin organización")}</span>'
        f'<span class="cust-chip">Canal: {esc(wa_lbl)}</span></div>', unsafe_allow_html=True)
    with b3:
        with st.container(horizontal=True, horizontal_alignment="right", gap="xsmall"):
            with st.popover("⋯", key=f"cust_det_more_{slug}"):
                st.button("Editar cliente", key=f"cust_det_edit_{slug}",
                          use_container_width=True, disabled=not is_admin,
                          on_click=lambda n=name: st.session_state.update(cust_edit=n))
                st.download_button("Exportar cliente (CSV)", data=_cust_csv([r]).encode("utf-8"),
                                   file_name=f"cliente_{slug}.csv", mime="text/csv",
                                   key=f"cust_det_csv_{slug}", use_container_width=True)
            st.button("+ Asignar ticket", key=f"cust_add_ticket_{slug}", type="primary",
                      on_click=lambda n=name: st.session_state.update(cust_assign=n))

    left, right = st.columns([1, 2.9])
    with left:
        with st.container(border=True):
            st.markdown(
                f'<div class="tw-sec-t" style="margin-bottom:8px;">CUSTOMER DETAILS</div>'
                f'<div class="tw-detail-row"><span>Email</span>'
                f'<span>{esc(c.get("email") or "—")}</span></div>'
                f'<div class="tw-detail-row"><span>Teléfono</span>'
                f'<span>{esc(c.get("phone") or "—")}</span></div>'
                f'<div class="tw-detail-row"><span>Organización</span>'
                f'<span>{esc(org or "—")}</span></div>'
                f'<div class="tw-detail-row"><span>Rol</span>'
                f'<span>{esc(role_lbl)}</span></div>'
                f'<div class="tw-detail-row"><span>Cliente desde</span>'
                f'<span>{esc(desde)}</span></div>'
                f'<div class="tw-detail-row"><span>Canal de comunicación</span>'
                f'<span>{esc(wa_lbl)}</span></div>'
                f'<div class="tw-detail-row"><span>Consentimiento</span>'
                f'<span>{esc(cons_txt)}</span></div>'
                f'<div class="tw-detail-row"><span>Tickets</span><span>{r["total"]}</span></div>'
                f'<div class="tw-detail-row"><span>Abiertos</span><span>{r["open"]}</span></div>'
                f'<div class="tw-detail-row"><span>Vencidos</span><span>{r["overdue"]}</span></div>'
                f'<div class="tw-detail-row"><span>Primer ticket</span>'
                f'<span>{esc(fdate(r["first"]))}</span></div>'
                f'<div class="tw-detail-row"><span>Última act.</span>'
                f'<span>{esc(fdate(r["last"]))}</span></div>',
                unsafe_allow_html=True)
        if is_admin:
            st.button("Editar cliente", key=f"cust_edit_side_{slug}", use_container_width=True,
                      on_click=lambda n=name: st.session_state.update(cust_edit=n))

    with right:
        k = st.columns(4)
        _cust_kpi(k[0], "Tickets", r["total"])
        _cust_kpi(k[1], "Vencidos", r["overdue"])
        _cust_kpi(k[2], "Tiempo medio", _cust_days(r["avg_days"]))
        _cust_kpi(k[3], "Tiempo total", _cust_days(r["sum_days"]))

        q1, q2 = st.columns([2.6, 1.2], vertical_alignment="center")
        busq = q1.text_input("Buscar ticket", placeholder="Buscar por ID o asunto…",
                             label_visibility="collapsed", key=f"cust_tk_q_{slug}")
        est = q2.selectbox("Estado", ["Todos"] + TASK_STATUSES, key=f"cust_tk_st_{slug}",
                           format_func=lambda x: "Todos" if x == "Todos" else L(x),
                           label_visibility="collapsed")
        tt = t.copy()
        if (busq or "").strip():
            b = busq.strip().lower()
            tt = tt[tt.id.astype(str).str.lower().str.contains(b, na=False)
                    | tt.title.astype(str).str.lower().str.contains(b, na=False)]
        if est != "Todos":
            tt = tt[tt.status == est]

        tab_t, tab_a, tab_e, tab_n = st.tabs(["Ticket", "Actividad", "Excepciones", "Notas"])
        with tab_t:
            if tt.empty:
                st.markdown('<div class="muted">Sin tickets con estos filtros.</div>',
                            unsafe_allow_html=True)
            else:
                prio = (tt["priority"] if "priority" in tt.columns
                        else pd.Series(["Medium"] * len(tt)))
                vdf = pd.DataFrame({
                    "Ticket ID": tt.id, "Asunto": tt.title,
                    "Prioridad": prio.fillna("Medium").map(lambda p: PRIORITY_ES.get(p, p)),
                    "Estado": tt.status.map(L),
                    "Vence": tt.due_at.map(fdate)})
                st.markdown('<div class="muted">Toca una fila para abrir el ticket.</div>',
                            unsafe_allow_html=True)
                tid = None
                try:
                    ev = st.dataframe(vdf, width="stretch", hide_index=True, on_select="rerun",
                                      selection_mode="single-row", key=f"cust_tk_table_{slug}")
                    rr = ev.selection.rows
                    if rr and rr[0] < len(tt):
                        tid = tt.iloc[rr[0]]["id"]
                except TypeError:
                    show_df(vdf)
                if tid is None:
                    st.session_state.pop("cust_tk_sel", None)
                elif tid != st.session_state.get("cust_tk_sel"):
                    st.session_state["cust_tk_sel"] = tid
                    goto("Ticket Workspace", sel_task=tid)
                    st.rerun()
        with tab_a:
            _cust_activity(name, t, my_exc)
        with tab_e:
            exception_list(my_exc.head(10), "cust_exc")
        with tab_n:
            notes_panel("customer", name, f"cust_note_{name}")


def render_sidebar():
    import streamlit.components.v1 as components
    import json

    with st.sidebar:
        # ---- Marca ----


        _name = st.session_state.get("auth_name") or ("Invitado" if not AUTH_ENABLED else "")
        _role = ("Administrador" if st.session_state.get("auth_role") == "admin"
                 else "Operador" if st.session_state.get("auth_role")
                 else "Acceso sin sesión")
        st.markdown(
            f'<div class="user-card" style="margin-top:2px">'
            f'<div class="user-avatar">'
            f'{esc("".join(p[0] for p in str(_name or "?").split()[:2]).upper() or "?")}</div>'
            f'<div style="flex:1;min-width:0">'
            f'<div class="user-name">{esc(_name)}</div>'
            f'<div class="user-role">{esc(_role)}</div></div></div>', unsafe_allow_html=True)
        st.button("Salir", key="side_logout", use_container_width=True, on_click=logout,
                  disabled=not st.session_state.get("auth_email"))

        # ---- Búsqueda global ----
        current_query = st.session_state.get("hub_search", "")
        st.markdown(
            f'<div class="nav-section">Buscar</div>'
            f'<div class="user-card" style="margin-top:0">'
            f'<div style="flex:1">'
            f'<div class="user-name">{esc(current_query) if current_query else "Sin búsqueda activa"}</div>'
            f'<div class="user-role">Búsqueda global (envío, lote, excepción)</div>'
            f'</div></div>',
            unsafe_allow_html=True)
        st.button("Ir a la búsqueda", key="side_go_search", on_click=goto,
                  args=("Resolution Hub",), use_container_width=True)

        # ---- Menú de navegación principal ----
        menu_items = [(label, NAV_ICONS[label], NAV_MAP[label]) for label in NAV_ITEMS]
        for label, icon, target in menu_items:
            if label == "Notification":
                st.button(f"{icon}  {label}", key="side_notif", use_container_width=True,
                          on_click=lambda: (st.session_state.update(_show_notif_modal=True,
                                                                    nav_section="Dashboard",
                                                                    _set_nav="Resolution Hub")))
            else:
                st.button(f"{icon}  {label}", key=f"side_{target}", use_container_width=True,
                          on_click=goto, args=(target,))

        # Tickets fijados + ayuda: misma sección que la referencia.
        render_sidebar_extras()
        _dark = theme_type() == "dark"
        st.button("Modo claro" if _dark else "Modo oscuro",
                  icon=":material/light_mode:" if _dark else ":material/dark_mode:",
                  key="side_theme", use_container_width=True, on_click=_toggle_theme)

def render_sidebar_extras():
    pins = st.session_state.setdefault("pinned_tickets", {})
    st.markdown('<div class="nav-section">Pinned Tickets</div>', unsafe_allow_html=True)
    if not pins:
        st.markdown('<div class="side-empty">Fija tickets desde el menú ⋯ de la lista.</div>',
                    unsafe_allow_html=True)
    for tid, title in list(pins.items())[:8]:
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        c1.button(_md_safe(f"{tid}  {title[:22]}"), key=f"side_pin_{tid}", help=title, on_click=goto,
                  args=("Ticket Workspace",), kwargs={"sel_task": tid}, use_container_width=True)
        c2.button("✕", key=f"side_unpin_{tid}", help="Quitar", on_click=_toggle_pin, args=(tid, title))
    if pins:
        st.button("Unpin All", key="side_unpin_all", use_container_width=True,
                  on_click=lambda: st.session_state.update(pinned_tickets={}))
    st.markdown('<div class="nav-help">◌ Help &amp; Support</div>', unsafe_allow_html=True)


def main():
    st.markdown(build_css(), unsafe_allow_html=True)
    init_db()
    if AUTH_ENABLED and not st.session_state.get("auth_email"):
        login_screen()
        return
    for k in [k for k in st.session_state.keys() if str(k).startswith("_set_")]:
        st.session_state[k[5:]] = st.session_state.pop(k)
    keep_state()
    st.session_state.setdefault("nav", PAGES[0])
    st.session_state.setdefault("current_user", get_setting("current_user"))

    render_sidebar()
    
    # --- POPUP FLOTANTE DE NOTIFICACIONES ---
    if st.session_state.get("_show_notif_modal"):
        @st.dialog(" ", width="large")
        def _show_notif_dialog():
            if st.button("✕", key="close_notif_modal", help="Cerrar"):
                st.session_state["_show_notif_modal"] = False
                st.rerun()
            render_notification_modal()
        _show_notif_dialog()
        
    show_flash()
    PAGE_FUNCS[st.session_state["nav"]]()


if __name__ == "__main__":
    main()