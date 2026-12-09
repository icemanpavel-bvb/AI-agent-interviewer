// Точка входа SPA. Маршруты:
//   /demo                — выбор сценария и старт (демо-режим, DEMO_MODE=true на бэкенде)
//   /i/:token            — интервью кандидата: согласие, чат; протокол показывается только в демо
//   /r/login             — вход рекрутера
//   /r                   — отклики и уведомления
//   /r/applications/:id  — протокол, оценка, исправления, решение
//   /r/vacancies[/:id]   — вакансии и сценарии
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import ChatPage from "./candidate/ChatPage";
import DemoPage from "./demo/DemoPage";
import ApplicationsPage from "./recruiter/ApplicationsPage";
import Layout from "./recruiter/Layout";
import LoginPage from "./recruiter/LoginPage";
import ReportPage from "./recruiter/ReportPage";
import VacanciesPage from "./recruiter/VacanciesPage";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/demo" element={<DemoPage />} />
        <Route path="/i/:token" element={<ChatPage />} />
        <Route path="/r/login" element={<LoginPage />} />
        <Route path="/r" element={<Layout />}>
          <Route index element={<ApplicationsPage />} />
          <Route path="applications/:id" element={<ReportPage />} />
          <Route path="vacancies" element={<VacanciesPage />} />
          <Route path="vacancies/:id" element={<VacanciesPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/demo" replace />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
