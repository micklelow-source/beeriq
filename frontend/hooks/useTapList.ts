"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import {
  type BeerQuery,
  fetchBreweryTapList,
  fetchCatalog,
  fetchOnTap,
  fetchWeeklyReport,
} from "@/services/tapList";

/** Beers on latest verified tap lists only. */
export function useOnTap(query: BeerQuery) {
  return useQuery({
    queryKey: ["on-tap", query],
    queryFn: () => fetchOnTap(query),
    placeholderData: keepPreviousData,
  });
}

/** The full discovered beer catalog (no claim of current availability). */
export function useCatalog(query: BeerQuery, enabled = true) {
  return useQuery({
    queryKey: ["catalog", query],
    queryFn: () => fetchCatalog(query),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useBreweryTapList(breweryId: string) {
  return useQuery({
    queryKey: ["tap-list", breweryId],
    queryFn: () => fetchBreweryTapList(breweryId),
    enabled: Boolean(breweryId),
  });
}

export function useWeeklyReport() {
  return useQuery({ queryKey: ["weekly-report"], queryFn: fetchWeeklyReport, staleTime: 60_000 });
}
