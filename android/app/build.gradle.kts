plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }
android {
    namespace = "br.futrody.studio"
    compileSdk = 34
    defaultConfig {
        applicationId = "br.futrody.studio"; minSdk = 26; targetSdk = 33
        versionCode = (System.getenv("VERSION_CODE") ?: "1").toInt(); versionName = System.getenv("VERSION_NAME") ?: "0.1.0-dev"
    }
    signingConfigs {
        create("release") {
            val ks = System.getenv("KEYSTORE_FILE")
            if (ks != null) { storeFile = file(ks); storePassword = System.getenv("KEYSTORE_PASSWORD"); keyAlias = System.getenv("KEY_ALIAS"); keyPassword = System.getenv("KEY_PASSWORD") }
        }
    }
    buildTypes {
        debug { manifestPlaceholders["cleartext"] = "true" }
        release { manifestPlaceholders["cleartext"] = "false"; isMinifyEnabled = false; if (System.getenv("KEYSTORE_FILE") != null) signingConfig = signingConfigs.getByName("release") }
    }
    buildFeatures { compose = true }
    composeOptions { kotlinCompilerExtensionVersion = "1.5.14" }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}
dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.06.00"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.activity:activity-compose:1.9.0")
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
}
