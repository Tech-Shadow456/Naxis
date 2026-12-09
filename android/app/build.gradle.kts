plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "com.naxis.phone"
    compileSdk = 34
    defaultConfig {
        applicationId = "com.naxis.phone"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "1.0"
        ndk { abiFilters += listOf("arm64-v8a") }   // Moto G64 and almost every modern phone
    }
    // A fixed signing key (kept in the repo on purpose: this app is only installed by you). Without it GitHub signs every build with a
    // new random key and Android refuses to update the app on your phone ("package conflicts") until you uninstall it and lose your data.
    signingConfigs {
        getByName("debug") {
            storeFile = file("../naxis-debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

chaquopy {
    defaultConfig { version = "3.12" }
}
